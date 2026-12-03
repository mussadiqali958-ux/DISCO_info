from __future__ import unicode_literals
import datetime
import gzip
import io
import json
import os
import subprocess
import sys
import threading
import traceback
import uuid
try:
    import Tkinter as tk
    import ttk
    import tkFileDialog as dialogs
    import tkMessageBox as messages
    import Queue as queue
except ImportError:
    import tkinter as tk
    from tkinter import ttk, filedialog as dialogs, messagebox as messages
    import queue
from model import LAYERS, HIERARCHY, build_catalog, filter_catalog, feeder_ids, string_type, HIERARCHY_LABELS, DEFAULT_HIERARCHY_SOURCE, hierarchy_sources, hierarchy_reference, hierarchy_option, hierarchy_value_matches, GROUP_SCOPES, EXPORT_SCOPES, group_export_selection, reference_feeders
from hierarchy_import import import_workbook

BASE = os.path.dirname(os.path.abspath(__file__))
STATE = os.path.join(os.environ.get('LOCALAPPDATA', os.path.expanduser('~')), 'DISCO Pilot')
if not os.path.isdir(STATE):
    os.makedirs(STATE)


def load_json(path, fallback):
    try:
        if path.endswith('.gz'):
            with gzip.open(path, 'rb') as handle:
                return json.loads(handle.read().decode('utf-8'))
        with io.open(path, encoding='utf-8') as handle:
            return json.load(handle)
    except (IOError, ValueError):
        return fallback


def save_json(path, value):
    with io.open(path, 'w', encoding='utf-8') as handle:
        handle.write(string_type(json.dumps(value, ensure_ascii=True, indent=2)))


class Application(object):
    def __init__(self, root):
        self.root = root
        root.title('DISCO Pilot | Live Network Export')
        width = min(1180, max(760, root.winfo_screenwidth() - 100))
        height = min(820, max(520, root.winfo_screenheight() - 130))
        root.geometry('{0}x{1}'.format(width, height))
        root.minsize(760, 500)
        self.config = load_json(os.path.join(STATE, 'settings.json'), {})
        self.hierarchy = load_json(os.path.join(STATE, 'hierarchy_v2.json.gz'), load_json(os.path.join(BASE, 'data', 'hierarchy.json.gz'), []))
        self.hierarchy_source = tk.StringVar(value=self.config.get('hierarchy_sheet', DEFAULT_HIERARCHY_SOURCE))
        self.reference_catalog = reference_feeders(self.hierarchy, self.hierarchy_source.get())
        self.live_rows = []
        self.catalog = []
        self.basket = {}
        self.snapshot = None
        self.process = None
        self.available = []
        self.pending_scope_fetch = False
        self.pending_export = None
        self.cancelled = False
        self.feeder_labels = {}
        self.events = queue.Queue()
        self.busy_controls = []
        self.page_canvases = {}
        self.search_timer = None
        self.source = tk.StringVar(value=self.config.get('source', ''))
        self.connection = tk.StringVar(value=self.config.get('connection', ''))
        self.query = tk.StringVar()
        self.search_mode = tk.StringVar(value='All')
        self.export_scope = tk.StringVar(value='Selected feeders')
        self.scope_note = tk.StringVar()
        self.levels = dict((key, tk.StringVar(value='All')) for key in HIERARCHY)
        self.layer_vars = dict((key, tk.BooleanVar(value=True)) for key, label, view, shape in LAYERS)
        self.status = tk.StringVar(value='Connect VPN, select your MXD or SDE file, then load live feeders.')
        self.summary = tk.StringVar(value='0 feeders selected')
        self.create_ui()
        self.update_filters()
        self.apply_scope_controls()
        root.report_callback_exception = self.callback_error
        root.protocol('WM_DELETE_WINDOW', self.close)
        self.poll_timer = root.after(150, self.poll)

    def callback_error(self, exception_type, exception, tb):
        details = ''.join(traceback.format_exception(exception_type, exception, tb))
        self.status.set('Interface error: ' + string_type(exception))
        self.log_message(details)
        self.tabs.select(2)
        messages.showerror('Interface error', string_type(exception) + '\n\nDetails were saved in the operation log.')

    def button(self, parent, text, command, **options):
        button = ttk.Button(parent, text=text, command=command, **options)
        self.busy_controls.append(button)
        return button

    def create_ui(self):
        style = ttk.Style()
        if 'clam' in style.theme_names():
            style.theme_use('clam')
        style.configure('Treeview', rowheight=24, font=('Segoe UI', 10))
        style.configure('Treeview.Heading', font=('Segoe UI', 10, 'bold'))
        style.configure('Title.TLabel', font=('Segoe UI', 17, 'bold'))
        style.configure('Accent.TButton', font=('Segoe UI', 10, 'bold'), padding=(12, 7))
        outer = ttk.Frame(self.root, padding=10)
        outer.pack(fill='both', expand=True)
        # Pack the action bar first so it always receives screen space.
        footer = ttk.Frame(outer, padding=(0, 7, 0, 0))
        footer.pack(side='bottom', fill='x')
        primary_actions = ttk.Frame(footer)
        primary_actions.pack(fill='x', pady=(0, 5))
        self.scope_export_button = self.button(primary_actions, 'Fetch & export ZIP', self.fetch_and_export, style='Accent.TButton')
        self.scope_export_button.pack(side='left')
        self.scope_label = ttk.Label(primary_actions, textvariable=self.scope_note, wraplength=600)
        self.scope_label.pack(side='left', padx=10, fill='x', expand=True)
        actions = ttk.Frame(footer)
        actions.pack(fill='x')
        self.fetch_button = self.button(actions, 'Fetch live data', self.fetch, style='Accent.TButton')
        self.fetch_button.pack(side='left')
        self.export_button = self.button(actions, 'Export ZIP', self.export)
        self.export_button.pack(side='left', padx=8)
        self.cancel_button = self.button(actions, 'Cancel operation', self.cancel)
        self.cancel_button.pack(side='right')
        ttk.Label(actions, textvariable=self.summary).pack(side='right', padx=10)
        progress = ttk.Frame(footer)
        progress.pack(fill='x', pady=(5, 0))
        self.progress = ttk.Progressbar(progress, mode='indeterminate', length=100)
        self.progress.pack(side='right')
        self.status_label = ttk.Label(progress, textvariable=self.status, wraplength=800)
        self.status_label.pack(side='left', fill='x', expand=True)
        heading = ttk.Frame(outer)
        heading.pack(fill='x')
        ttk.Label(heading, text='DISCO Live Network Export', style='Title.TLabel').pack(side='left')
        ttk.Label(heading, text='Pilot 0.1.6').pack(side='right')
        connection = ttk.LabelFrame(outer, text='Server connection', padding=6)
        connection.pack(fill='x', pady=6)
        for row, (label, variable, kind) in enumerate([('MXD or SDE', self.source, 'source'), ('SDE override', self.connection, 'connection')]):
            ttk.Label(connection, text=label).grid(row=row, column=0, sticky='w', padx=4, pady=3)
            entry = ttk.Entry(connection, textvariable=variable, width=35)
            entry.grid(row=row, column=1, sticky='ew', padx=4)
            self.busy_controls.append(entry)
            self.button(connection, 'Browse', lambda k=kind: self.browse(k)).grid(row=row, column=2, padx=4)
        connection.columnconfigure(1, weight=1)
        self.load_button = self.button(connection, 'Load live feeders', self.connect)
        self.load_button.grid(row=0, column=3, padx=4)
        self.button(connection, 'Import hierarchy', self.import_hierarchy).grid(row=1, column=3, padx=4)
        ttk.Label(connection, text='Hierarchy source').grid(row=2, column=0, sticky='w', padx=4, pady=3)
        self.source_box = ttk.Combobox(connection, textvariable=self.hierarchy_source, state='readonly', values=hierarchy_sources(self.hierarchy) or [DEFAULT_HIERARCHY_SOURCE, 'Feeders List', 'FID'], width=28)
        self.source_box.grid(row=2, column=1, sticky='ew', padx=4, pady=3)
        self.source_box.bind('<<ComboboxSelected>>', self.change_hierarchy_source)
        self.busy_controls.append(self.source_box)
        self.hierarchy_note = tk.StringVar()
        ttk.Label(connection, textvariable=self.hierarchy_note, wraplength=900).grid(row=3, column=0, columnspan=4, sticky='w', padx=4)
        tabs = ttk.Notebook(outer)
        tabs.pack(fill='both', expand=True)
        selection = self.scroll_page(tabs, 'Select and fetch')
        preview = self.scroll_page(tabs, 'Fetched data')
        logs = ttk.Frame(tabs, padding=8)
        tabs.add(logs, text='Operation log')
        self.tabs = tabs
        scope_row = ttk.Frame(selection)
        scope_row.pack(fill='x', pady=(0, 5))
        ttk.Label(scope_row, text='Export scope').pack(side='left')
        self.scope_box = ttk.Combobox(scope_row, textvariable=self.export_scope, values=EXPORT_SCOPES, state='readonly', width=24)
        self.scope_box.pack(side='left', padx=8)
        self.scope_box.bind('<<ComboboxSelected>>', self.scope_changed)
        self.busy_controls.append(self.scope_box)
        ttk.Label(selection, text='Circle > Division > Subdivision > Grid > Feeder').pack(anchor='w', pady=(0, 6))
        filters = ttk.Frame(selection)
        filters.pack(fill='x')
        self.level_boxes = {}
        for i, key in enumerate(HIERARCHY):
            column = i % 2
            row = (i // 2) * 2
            ttk.Label(filters, text=HIERARCHY_LABELS[key]).grid(row=row, column=column, sticky='w')
            box = ttk.Combobox(filters, textvariable=self.levels[key], values=['All'], state='readonly', width=22)
            box.grid(row=row + 1, column=column, sticky='ew', padx=(0, 8), pady=(0, 5))
            box.bind('<<ComboboxSelected>>', lambda event, k=key: self.level_changed(k))
            self.level_boxes[key] = box
            filters.columnconfigure(column, weight=1)
            self.busy_controls.append(box)
        search = ttk.Frame(selection)
        search.pack(fill='x', pady=5)
        mode = ttk.Combobox(search, textvariable=self.search_mode, values=['All', 'ID', 'Code', 'Name'], state='readonly', width=7)
        self.search_box = mode
        mode.pack(side='left')
        mode.bind('<<ComboboxSelected>>', lambda event: self.render_results())
        self.search_entry = ttk.Entry(search, textvariable=self.query)
        self.search_entry.pack(side='left', fill='x', expand=True, padx=6)
        self.search_entry.bind('<KeyRelease>', self.schedule_search)
        self.search_entry.bind('<Return>', lambda event: self.add_selected() if self.results.selection() else self.add_query_ids())
        self.matching_button = self.button(search, 'Add matching', self.add_matching)
        self.matching_button.pack(side='right')
        self.search_hint = tk.StringVar(value='Load live feeders to search names and codes, or add a feeder ID below to fetch directly.')
        ttk.Label(selection, textvariable=self.search_hint, wraplength=900).pack(anchor='w', pady=(0, 4))
        self.results = self.table(selection, ['id', 'codes', 'names', 'circle', 'division', 'subdivision', 'substation', 'mapping'], height=6)
        self.results.bind('<Double-1>', lambda event: self.add_selected())
        choices = ttk.Frame(selection)
        choices.pack(fill='x', pady=5)
        self.selection_buttons = []
        for label, command in [('Add selected rows', self.add_selected), ('Remove selected', self.remove_selected), ('Clear selection', self.clear_selection)]:
            control = self.button(choices, label, command)
            control.pack(side='left', padx=(0, 5))
            self.selection_buttons.append(control)
        direct = ttk.Frame(selection)
        direct.pack(fill='x', pady=5)
        ttk.Label(direct, text='Feeder ID / name').pack(side='left')
        self.manual_ids = ttk.Combobox(direct, width=40, state='normal')
        self.manual_ids.pack(side='left', fill='x', expand=True, padx=6)
        self.manual_ids.bind('<Return>', lambda event: self.add_ids())
        self.manual_ids.bind('<<ComboboxSelected>>', self.choose_feeder)
        self.manual_ids.bind('<KeyRelease>', lambda event: self.update_feeder_choices(typed=True))
        self.busy_controls.append(self.manual_ids)
        self.add_ids_button = self.button(direct, 'Add feeder / IDs', self.add_ids)
        self.add_ids_button.pack(side='left')
        ttk.Label(selection, text='Selected feeders').pack(anchor='w')
        self.selected = self.table(selection, ['id', 'codes', 'names'] + HIERARCHY, height=3)
        layers = ttk.LabelFrame(selection, text='Layers to fetch', padding=5)
        layers.pack(fill='x', pady=5)
        for i, (key, label, view, shape) in enumerate(LAYERS):
            control = ttk.Checkbutton(layers, text=label, variable=self.layer_vars[key])
            control.grid(row=i // 3, column=i % 3, sticky='w', padx=8, pady=3)
            self.busy_controls.append(control)
        ttk.Label(preview, text='Select a layer to preview up to 50 fetched records.', wraplength=800).pack(anchor='w')
        self.counts = self.table(preview, ['layer', 'feeder', 'rows', 'finished_utc'], height=6)
        self.counts.bind('<<TreeviewSelect>>', self.show_sample)
        self.sample = self.table(preview, ['record'], height=8)
        self.fetch_info = tk.StringVar(value='Fetch data to see records here.')
        ttk.Label(preview, textvariable=self.fetch_info, wraplength=850).pack(anchor='w', pady=5)
        self.button(preview, 'Open snapshot folder', self.open_snapshot).pack(anchor='w')
        self.log = tk.Text(logs, wrap='word', height=10)
        log_scroll = ttk.Scrollbar(logs, orient='vertical', command=self.log.yview)
        self.log.configure(yscrollcommand=log_scroll.set)
        log_scroll.pack(side='right', fill='y')
        self.log.pack(fill='both', expand=True)
        self.log.configure(state='disabled')
        self.log_message('Pilot 0.1.6 ready. Select a source, then load feeders or add IDs directly.')
        self.root.bind_all('<MouseWheel>', self.mouse_scroll, add='+')
        self.root.bind_all('<Button-4>', self.mouse_scroll, add='+')
        self.root.bind_all('<Button-5>', self.mouse_scroll, add='+')
        self.root.bind('<Configure>', self.resize_status, add='+')

    def resize_status(self, event):
        if event.widget == self.root:
            self.status_label.configure(wraplength=max(250, event.width - 150))
            self.scope_label.configure(wraplength=max(250, event.width - 300))

    def scroll_page(self, tabs, label):
        page = ttk.Frame(tabs)
        tabs.add(page, text=label)
        canvas = tk.Canvas(page, highlightthickness=0, borderwidth=0)
        scrollbar = ttk.Scrollbar(page, orient='vertical', command=canvas.yview)
        canvas.configure(yscrollcommand=scrollbar.set)
        scrollbar.pack(side='right', fill='y')
        canvas.pack(side='left', fill='both', expand=True)
        inner = ttk.Frame(canvas, padding=8)
        window = canvas.create_window((0, 0), window=inner, anchor='nw')
        inner.bind('<Configure>', lambda event: canvas.configure(scrollregion=canvas.bbox('all')))
        canvas.bind('<Configure>', lambda event: canvas.itemconfigure(window, width=event.width))
        canvas.bind('<MouseWheel>', self.mouse_scroll)
        canvas.bind('<Button-4>', self.mouse_scroll)
        canvas.bind('<Button-5>', self.mouse_scroll)
        self.page_canvases[str(page)] = canvas
        return inner

    def mouse_scroll(self, event):
        direction = -1 if getattr(event, 'delta', 0) > 0 or getattr(event, 'num', 0) == 4 else 1
        widget = event.widget
        if isinstance(widget, ttk.Treeview):
            start, end = widget.yview()
            if (direction < 0 and start > 0) or (direction > 0 and end < 1):
                # Treeview's class binding already scrolls its own rows.
                return
        canvas = self.page_canvases.get(self.tabs.select())
        if canvas and canvas.bbox('all') and canvas.bbox('all')[3] > canvas.winfo_height():
            canvas.yview_scroll(direction * 3, 'units')
            return 'break'

    def schedule_search(self, event=None):
        if self.search_timer:
            self.root.after_cancel(self.search_timer)
        self.search_timer = self.root.after(180, self.render_results)

    def add_query_ids(self):
        if self.query.get().strip() and self.search_mode.get() == 'ID':
            self.manual_ids.delete(0, 'end')
            self.manual_ids.insert(0, self.query.get())
            self.add_ids()

    def table(self, parent, columns, height):
        frame = ttk.Frame(parent)
        frame.pack(fill='x', expand=False, pady=3)
        tree = ttk.Treeview(frame, columns=columns, show='headings', selectmode='extended', height=height)
        for column in columns:
            tree.heading(column, text={'id': 'Feeder ID', 'codes': 'Feeder code', 'names': 'Feeder name', 'substation': 'Grid'}.get(column, column.replace('_', ' ').title()))
            tree.column(column, width=150, minwidth=65, stretch=False)
        vertical = ttk.Scrollbar(frame, orient='vertical', command=tree.yview)
        horizontal = ttk.Scrollbar(frame, orient='horizontal', command=tree.xview)
        tree.configure(yscrollcommand=vertical.set, xscrollcommand=horizontal.set)
        tree.grid(row=0, column=0, sticky='nsew')
        vertical.grid(row=0, column=1, sticky='ns')
        horizontal.grid(row=1, column=0, sticky='ew')
        frame.columnconfigure(0, weight=1)
        frame.rowconfigure(0, weight=1)
        return tree

    def log_message(self, text):
        timestamp = datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S')
        line = timestamp + '  ' + text
        self.log.configure(state='normal')
        self.log.insert('end', line + '\n')
        self.log.see('end')
        self.log.configure(state='disabled')
        with io.open(os.path.join(STATE, 'operations.log'), 'a', encoding='utf-8') as handle:
            handle.write(line + '\n')

    def browse(self, kind):
        types = [('ArcMap / database connection', '*.mxd *.sde')] if kind == 'source' else [('Database connection', '*.sde')]
        path = dialogs.askopenfilename(filetypes=types)
        if path:
            (self.source if kind == 'source' else self.connection).set(path)

    def import_hierarchy(self):
        path = dialogs.askopenfilename(title='Select FESCO Field Survey workbook', filetypes=[('Excel workbook', '*.xlsx')])
        if not path:
            return
        try:
            rows = import_workbook(path)
            sources = hierarchy_sources(rows)
            if not sources:
                raise ValueError('This workbook has no circle, division, subdivision or grid reference values.')
            with gzip.open(os.path.join(STATE, 'hierarchy_v2.json.gz'), 'wb') as handle:
                handle.write(json.dumps(rows, ensure_ascii=True).encode('utf-8'))
            self.hierarchy = rows
            self.source_box['values'] = sources
            if self.hierarchy_source.get() not in sources:
                self.hierarchy_source.set(DEFAULT_HIERARCHY_SOURCE if DEFAULT_HIERARCHY_SOURCE in sources else ('FID' if 'FID' in sources else sources[0]))
            self.snapshot = None
            self.reference_catalog = reference_feeders(rows, self.hierarchy_source.get())
            self.catalog = build_catalog(self.live_rows, rows, self.hierarchy_source.get())
            # Existing basket records must be selected again after hierarchy changes.
            self.basket.clear()
            self.render_basket()
            for key in HIERARCHY:
                self.levels[key].set('All')
            self.update_filters()
            self.render_results()
            self.refresh_scope()
            self.apply_scope_controls()
            self.log_message('Imported {0} hierarchy reference entries locally.'.format(len(rows)))
            messages.showinfo('Hierarchy imported', 'Imported {0} feeder reference entries. Load live feeders or select them again.'.format(len(rows)))
        except Exception as error:
            messages.showerror('Hierarchy import failed', string_type(error))

    def change_hierarchy_source(self, event=None):
        self.snapshot = None
        self.basket.clear()
        self.render_basket()
        self.reference_catalog = reference_feeders(self.hierarchy, self.hierarchy_source.get())
        self.catalog = build_catalog(self.live_rows, self.hierarchy, self.hierarchy_source.get())
        for variable in self.levels.values():
            variable.set('All')
        self.update_filters()
        self.render_results()
        self.refresh_scope()
        self.apply_scope_controls()
        self.status.set('Hierarchy source: ' + self.hierarchy_source.get() + '. Select the hierarchy and load live feeders.')

    def scope_changed(self, event=None):
        self.snapshot = None
        self.pending_scope_fetch = False
        self.pending_export = None
        self.basket.clear()
        self.manual_ids.delete(0, 'end')
        key = GROUP_SCOPES.get(self.export_scope.get())
        if key:
            for lower in HIERARCHY[HIERARCHY.index(key) + 1:]:
                self.levels[lower].set('All')
        self.update_filters()
        self.refresh_scope()
        self.apply_scope_controls()
        self.render_results()

    def apply_scope_controls(self):
        key = GROUP_SCOPES.get(self.export_scope.get())
        for index, level in enumerate(HIERARCHY):
            disabled = key is not None and index > HIERARCHY.index(key)
            self.level_boxes[level].state(['disabled'] if disabled else ['!disabled'])
        for control in self.selection_buttons + [self.manual_ids, self.add_ids_button, self.search_entry, self.search_box, self.matching_button]:
            control.state(['disabled'] if key else ['!disabled'])

    def scope_details(self):
        reference = hierarchy_reference(self.hierarchy, self.hierarchy_source.get())
        levels = dict((key, variable.get()) for key, variable in self.levels.items())
        return group_export_selection(self.catalog, reference, self.export_scope.get(), levels)

    def refresh_scope(self):
        if self.export_scope.get() not in GROUP_SCOPES:
            self.scope_note.set('Select feeder IDs/names, or choose a whole-area export scope.')
            self.render_basket()
            return None
        try:
            rows, coverage = self.scope_details()
        except ValueError as error:
            self.basket.clear()
            self.scope_note.set(string_type(error))
            self.render_basket()
            return None
        for key, value in coverage['hierarchy'].items():
            self.levels[key].set(value)
        self.basket = dict((row['id'], row) for row in rows)
        unlinked = len(coverage['unlinked_feeder_codes'])
        self.scope_note.set('{0}: {1} live feeders | {2} unlinked workbook codes (see summary).'.format(self.export_scope.get(), len(rows), unlinked))
        self.render_basket()
        self.update_filters()
        return coverage

    def feeder_options(self):
        choices = dict((row['id'], row) for row in self.reference_catalog)
        choices.update((row['id'], row) for row in self.catalog)
        return list(choices.values())

    def update_feeder_choices(self, typed=False):
        levels = dict((key, value.get()) for key, value in self.levels.items() if value.get() != 'All')
        choices = self.feeder_options()
        rows = filter_catalog(choices, levels=levels)
        labels = {}
        for row in rows:
            label = '{0} | {1} | Code {2}'.format(row['id'], ', '.join(row.get('names', [])), ', '.join(row.get('codes', [])))
            labels[label] = row['id']
        self.feeder_labels = labels
        query = self.manual_ids.get().strip().lower() if typed else ''
        self.manual_ids['values'] = sorted((label for label in labels if not query or query in label.lower()), key=lambda label: labels[label])

    def choose_feeder(self, event=None):
        self.add_ids()

    def prepare_fetch_selection(self, require_live=True):
        if not self.source.get().strip():
            raise ValueError('Select your MXD or SDE file first.')
        if not any(variable.get() for variable in self.layer_vars.values()):
            raise ValueError('Choose at least one layer to fetch.')
        coverage = None
        if self.export_scope.get() in GROUP_SCOPES:
            coverage = self.refresh_scope()
            if coverage is None:
                raise ValueError(self.scope_note.get())
            if require_live and not self.basket:
                raise ValueError('No live feeders match this hierarchy. Check the hierarchy mapping and operation log.')
        else:
            if not self.basket and self.manual_ids.get().strip():
                self.add_ids()
            if not self.basket:
                self.add_query_ids()
            if not self.basket:
                raise ValueError('Choose a feeder from the dropdown or enter feeder IDs.')
            if self.export_scope.get() == 'Single feeder' and len(self.basket) != 1:
                raise ValueError('Single feeder scope requires exactly one feeder.')
        return self.selection(), coverage

    def fetch_and_export(self):
        if self.process:
            return
        try:
            self.prepare_fetch_selection(require_live=False)
        except ValueError as error:
            messages.showinfo('Selection', string_type(error))
            return
        filename = 'FESCO_' + self.export_scope.get().replace(' ', '_') + '_' + datetime.datetime.now().strftime('%Y%m%d_%H%M%S') + '.zip'
        output = dialogs.asksaveasfilename(initialfile=filename, defaultextension='.zip', filetypes=[('ZIP archive', '*.zip')])
        if output:
            if os.path.exists(output):
                messages.showerror('Output exists', 'Choose a new ZIP filename.')
                return
            self.fetch(output=output)

    def connect(self):
        if not self.source.get().strip():
            messages.showinfo('Connection', 'Choose your FESCO MXD or SDE file first.')
            return
        self.start('catalog', {})

    def level_changed(self, key):
        index = HIERARCHY.index(key)
        for following in HIERARCHY[index + 1:]:
            self.levels[following].set('All')
        if self.export_scope.get() == 'Single feeder':
            self.basket.clear()
            self.manual_ids.delete(0, 'end')
        self.update_filters()
        self.refresh_scope()
        self.render_results()

    def update_filters(self):
        reference = hierarchy_reference(self.hierarchy, self.hierarchy_source.get())
        codes = set(row.get('code') for row in reference if row.get('code'))
        missing = sum(not row.get('substation') for row in reference)
        self.hierarchy_note.set('{0:,} feeder codes | {1} circles | {2} divisions | {3} subdivisions | {4} grid codes | {5} missing grid'.format(len(codes), len(set(row.get('circle') for row in reference if row.get('circle'))), len(set(row.get('division') for row in reference if row.get('division'))), len(set(row.get('subdivision') for row in reference if row.get('subdivision'))), len(set(row.get('grid_code') for row in reference if row.get('grid_code'))), missing))
        # Workbook branches are available before the VPN connection is opened.
        rows = reference + self.catalog
        for index, key in enumerate(HIERARCHY):
            parents = dict((parent, self.levels[parent].get()) for parent in HIERARCHY[:index] if self.levels[parent].get() != 'All')
            matching = [row for row in rows if all(hierarchy_value_matches(row, parent, value) for parent, value in parents.items())]
            options = sorted(set(hierarchy_option(row, key) for row in matching if row.get(key)))
            if self.levels[key].get() not in ['All'] + options:
                self.levels[key].set('All')
            self.level_boxes[key]['values'] = ['All'] + options

    def matching(self):
        if self.export_scope.get() in GROUP_SCOPES:
            try:
                return self.scope_details()[0]
            except ValueError:
                return []
        levels = dict((key, variable.get()) for key, variable in self.levels.items() if variable.get() != 'All')
        return filter_catalog(self.catalog, self.query.get(), levels, self.search_mode.get())

    def render_results(self):
        self.search_timer = None
        self.update_feeder_choices()
        for value in self.results.get_children():
            self.results.delete(value)
        matches = self.matching()
        if self.catalog:
            self.search_hint.set('{0} live feeders loaded. {1} match the current search and hierarchy.'.format(len(self.catalog), len(matches)))
        for row in matches:
            self.results.insert('', 'end', iid=str(row['id']), values=self.display(row, ['id', 'codes', 'names'] + HIERARCHY + ['mapping']))

    def display(self, row, columns):
        return [', '.join(row.get(k, [])) if k in ('codes', 'names') else (hierarchy_option(row, k) if k == 'substation' else row.get(k, '')) for k in columns]

    def add_selected(self):
        identities = set(int(value) for value in self.results.selection())
        self.add_rows([r for r in self.catalog if r['id'] in identities])

    def add_matching(self):
        rows = self.matching()
        if len(rows) > 30 and not messages.askyesno('Add feeders', 'Add all {0} matching feeders?'.format(len(rows))):
            return
        self.add_rows(rows)

    def add_rows(self, rows):
        if self.process or self.export_scope.get() in GROUP_SCOPES:
            return
        for row in rows:
            self.basket[row['id']] = row
        self.render_basket()

    def add_ids(self):
        if self.process or self.export_scope.get() in GROUP_SCOPES:
            return
        text = self.manual_ids.get().strip()
        text = str(self.feeder_labels[text]) if text in self.feeder_labels else text
        try:
            values = feeder_ids(text.split(','))
            if self.export_scope.get() == 'Single feeder':
                if len(values) != 1:
                    raise ValueError('Choose one feeder ID for Single feeder scope.')
                self.basket.clear()
        except ValueError as error:
            messages.showerror('Feeder IDs', string_type(error))
            return
        choices = self.feeder_options()
        lookup = dict((r['id'], r) for r in choices)
        self.add_rows([lookup.get(i, {'id': i, 'codes': [], 'names': [], 'mapping': 'Manual ID'}) for i in values])
        if self.export_scope.get() == 'Single feeder' and self.basket:
            chosen = self.basket[values[0]]
            for key in HIERARCHY:
                self.levels[key].set(hierarchy_option(chosen, key) or 'All')
            self.update_filters()
            self.render_results()

    def remove_selected(self):
        for value in self.selected.selection():
            self.basket.pop(int(value), None)
        self.render_basket()

    def clear_selection(self):
        self.basket.clear()
        self.render_basket()

    def render_basket(self):
        for value in self.selected.get_children():
            self.selected.delete(value)
        for identity in sorted(self.basket):
            self.selected.insert('', 'end', iid=str(identity), values=self.display(self.basket[identity], ['id', 'codes', 'names'] + HIERARCHY))
        self.summary.set('{0} feeders selected'.format(len(self.basket)))

    def selection(self):
        return {'source': self.source.get().strip(), 'connection': self.connection.get().strip(),
                'export_scope': self.export_scope.get(),
                'scope_levels': dict((key, self.levels[key].get()) for key in HIERARCHY[:HIERARCHY.index(GROUP_SCOPES[self.export_scope.get()]) + 1]) if self.export_scope.get() in GROUP_SCOPES else {},
                'hierarchy_source': self.hierarchy_source.get(), 'ids': sorted(self.basket), 'layers': [key for key, label, view, shape in LAYERS if self.layer_vars[key].get()]}

    def fetch(self, output=None, refresh_scope=True):
        if self.process:
            return
        self.pending_export = None
        self.pending_scope_fetch = False
        grouped = self.export_scope.get() in GROUP_SCOPES
        try:
            selected, coverage = self.prepare_fetch_selection(require_live=not grouped or not refresh_scope)
        except ValueError as error:
            messages.showinfo('Selection', string_type(error))
            return
        self.snapshot = None
        if grouped and refresh_scope:
            self.pending_scope_fetch = True
            self.pending_export = output
            self.start('catalog', {})
            return
        unavailable = set(selected['layers']) - set(self.available) if self.available else set()
        if unavailable:
            messages.showerror('Unavailable layers', 'These layers were unavailable at connection check: ' + ', '.join(sorted(unavailable)))
            return
        self.pending_export = output
        self.fetch_info.set('Fetching the selected scope. Export becomes available after a successful fetch.')
        selected['selection'] = dict(selected)
        selected['feeders'] = [self.basket[i] for i in sorted(self.basket)]
        selected['scope_summary'] = coverage
        self.start('fetch', selected)

    def export(self):
        if not self.snapshot:
            messages.showinfo('Fetch required', 'Fetch the selected live data first.')
            return
        if self.snapshot['manifest']['selection'] != self.selection():
            messages.showinfo('Selection changed', 'The source, feeders or layers have changed. Fetch the new selection before exporting.')
            return
        filename = 'FESCO_export_' + datetime.datetime.now().strftime('%Y%m%d_%H%M%S') + '.zip'
        output = dialogs.asksaveasfilename(initialfile=filename, defaultextension='.zip', filetypes=[('ZIP archive', '*.zip')])
        if output:
            self.start('export', {'snapshot': self.snapshot['snapshot'], 'output': output})

    def start(self, action, payload):
        if self.process:
            return
        job = os.path.join(STATE, 'jobs', uuid.uuid4().hex)
        os.makedirs(job)
        request = dict(payload)
        request.update(action=action)
        request.setdefault('source', self.source.get().strip())
        request.setdefault('connection', self.connection.get().strip())
        if action == 'catalog':
            self.catalog = []
            self.available = []
            self.basket.clear()
            self.render_basket()
            self.render_results()
        save_json(os.path.join(STATE, 'settings.json'), {'source': self.source.get(), 'connection': self.connection.get(), 'hierarchy_sheet': self.hierarchy_source.get()})
        self.cancelled = False
        self.request = request
        self.job = job
        self.result_path = os.path.join(job, 'result.json')
        save_json(os.path.join(job, 'request.json'), request)
        options = {}
        if os.name == 'nt':
            options['creationflags'] = 0x08000000
        # Use console Python for the redirected worker streams even when the GUI
        # was launched by pythonw.exe. pythonw can leave stdout/stderr unavailable.
        executable = sys.executable
        if os.path.basename(executable).lower() == 'pythonw.exe':
            executable = os.path.join(os.path.dirname(executable), 'python.exe')
        # Inherit the native environment. Python 2.7's Windows CreateProcess
        # rejects Unicode keys/values in an explicitly supplied env dictionary.
        try:
            self.process = subprocess.Popen([executable, os.path.join(BASE, 'worker.py'), os.path.join(job, 'request.json'), self.result_path], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, **options)
            self.process.stdin.close()
        except Exception as error:
            self.process = None
            self.pending_scope_fetch = False
            self.pending_export = None
            self.status.set('Start failed: ' + string_type(error))
            self.log_message('Worker could not start: ' + string_type(error))
            self.tabs.select(2)
            messages.showerror('Start failed', string_type(error))
            return
        self.status.set('Starting ' + action + '...')
        self.progress.start(12)
        for control in self.busy_controls:
            # Keep cancellation available while the worker is running.
            if isinstance(control, ttk.Button) and control.cget('text') == 'Cancel operation':
                continue
            control.state(['disabled'])
        self.log_message('Started ' + action + '. Details: ' + job)
        def read_output(process):
            for line in iter(process.stdout.readline, b''):
                self.events.put(line.decode('utf-8', 'replace').strip())
            process.stdout.close()
        threading.Thread(target=read_output, args=(self.process,)).start()

    def poll(self):
        while not self.events.empty():
            line = self.events.get_nowait()
            if line:
                self.status.set(line)
                self.log_message(line)
        if self.process and self.process.poll() is not None:
            code = self.process.returncode
            self.process = None
            self.progress.stop()
            for control in self.busy_controls:
                control.state(['!disabled'])
            self.apply_scope_controls()
            response = load_json(self.result_path, {'ok': False, 'error': 'Worker stopped before producing a result (exit code {0}). See the operation log.'.format(code)})
            if self.cancelled:
                self.cancelled = False
                self.status.set('Operation cancelled.')
                self.log_message('Operation cancelled.')
            elif response.get('ok') and code == 0:
                self.finished(self.request['action'], response['data'])
            else:
                self.pending_scope_fetch = False
                self.pending_export = None
                error = response.get('error', 'Worker failed.')
                self.status.set('Failed: ' + error[:220])
                self.tabs.select(2)
                self.log_message(error + '\n' + response.get('details', '') + '\n' + response.get('traceback', ''))
                messages.showerror('Operation failed', error + '\n\nDetailed log: ' + self.job)
        self.poll_timer = self.root.after(150, self.poll)

    def finished(self, action, data):
        if action == 'catalog':
            self.log_message('Read method: ' + data.get('engine', 'database connection'))
            self.live_rows = data['feeders']
            self.catalog = build_catalog(self.live_rows, self.hierarchy, self.hierarchy_source.get())
            self.available = data['available']
            self.update_filters()
            self.refresh_scope()
            self.apply_scope_controls()
            self.render_results()
            counts = {}
            for row in self.catalog:
                counts[row['mapping']] = counts.get(row['mapping'], 0) + 1
            self.log_message('Live feeders: {0}. Hierarchy mapping: {1}'.format(len(self.catalog), counts))
            for warning in data.get('warnings', []):
                self.log_message('Connection warning: ' + warning)
            self.status.set('Loaded {0} live feeders. Search or select a hierarchy.'.format(len(self.catalog)))
            if data.get('warnings'):
                self.tabs.select(2)
                messages.showwarning('Some layers unavailable', '\n'.join(data['warnings']))
            if self.pending_scope_fetch:
                output = self.pending_export
                self.pending_scope_fetch = False
                self.fetch(output=output, refresh_scope=False)
        elif action == 'fetch':
            self.snapshot = data
            for value in self.counts.get_children():
                self.counts.delete(value)
            for entry in data['manifest']['layers']:
                self.counts.insert('', 'end', iid=entry['key'], values=[entry['label'], 'All selected', entry['rows'], entry['finished_at']])
                for identity, count in sorted(entry['counts'].items(), key=lambda pair: int(pair[0])):
                    self.counts.insert('', 'end', iid=entry['key'] + '.' + identity, values=[entry['label'], identity, count, entry['finished_at']])
                self.log_message(entry['label'] + ' per-feeder counts: ' + json.dumps(entry['counts']))
            self.fetch_info.set('Stored snapshot: ' + data['snapshot'] + '. Fetch finished (UTC): ' + data['manifest']['finished_at'])
            self.tabs.select(1)
            self.status.set('Fetch complete. Review records, then export the fetched selection.')
            if self.pending_export:
                output = self.pending_export
                self.pending_export = None
                self.start('export', {'snapshot': self.snapshot['snapshot'], 'output': output})
        elif action == 'export':
            self.status.set('Export saved: ' + data['output'])
            messages.showinfo('Export complete', 'Saved one ZIP containing {0} layers and hierarchy_summary.csv.\nUnlinked workbook feeder codes: {1}\n\n{2}'.format(data['layers'], data.get('unlinked_count', 0), data['output']))
        self.log_message(action.title() + ' completed.')

    def show_sample(self, event=None):
        if not self.snapshot or not self.counts.selection():
            return
        key = self.counts.selection()[0].split('.')[0]
        entry = next(r for r in self.snapshot['manifest']['layers'] if r['key'] == key)
        for value in self.sample.get_children():
            self.sample.delete(value)
        self.sample['columns'] = entry['fields']
        for column in entry['fields']:
            self.sample.heading(column, text=column)
            self.sample.column(column, width=145, stretch=False)
        for row in entry['sample']:
            self.sample.insert('', 'end', values=['' if v is None else v for v in row])

    def open_snapshot(self):
        if self.snapshot and os.name == 'nt':
            os.startfile(self.snapshot['snapshot'])

    def cancel(self):
        if self.process and messages.askyesno('Cancel', 'Stop the current operation? Incomplete fetches will remain in the job folder for diagnosis.'):
            self.cancelled = True
            self.pending_scope_fetch = False
            self.pending_export = None
            if self.process.poll() is None:
                self.process.terminate()
            self.log_message('Cancellation requested.')

    def close(self):
        if self.process:
            if not messages.askyesno('Operation running', 'Stop the running operation and close?'):
                return
            self.process.terminate()
            self.process.wait()
        if self.search_timer:
            self.root.after_cancel(self.search_timer)
        self.root.after_cancel(self.poll_timer)
        self.root.destroy()


if __name__ == '__main__':
    root = tk.Tk()
    try:
        Application(root)
        root.mainloop()
    except Exception:
        details = traceback.format_exc()
        with io.open(os.path.join(STATE, 'startup_error.txt'), 'w', encoding='utf-8') as handle:
            handle.write(string_type(details))
        messages.showerror('DISCO could not start', details)
        root.destroy()
