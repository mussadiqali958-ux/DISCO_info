from __future__ import unicode_literals
import datetime
import gzip
import io
import json
import os
import subprocess
import sys
import threading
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
from model import LAYERS, HIERARCHY, build_catalog, filter_catalog, feeder_ids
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
        handle.write(json.dumps(value, ensure_ascii=True, indent=2))


class Application(object):
    def __init__(self, root):
        self.root = root
        root.title('DISCO Pilot | Live Network Export')
        root.geometry('1240x860')
        root.minsize(1000, 700)
        self.config = load_json(os.path.join(STATE, 'settings.json'), {})
        self.hierarchy = load_json(os.path.join(STATE, 'hierarchy.json.gz'), load_json(os.path.join(BASE, 'data', 'hierarchy.json.gz'), []))
        self.live_rows = []
        self.catalog = []
        self.basket = {}
        self.snapshot = None
        self.process = None
        self.available = []
        self.events = queue.Queue()
        self.busy_controls = []
        self.source = tk.StringVar(value=self.config.get('source', ''))
        self.connection = tk.StringVar(value=self.config.get('connection', ''))
        self.query = tk.StringVar()
        self.search_mode = tk.StringVar(value='All')
        self.levels = dict((key, tk.StringVar(value='All')) for key in HIERARCHY)
        self.layer_vars = dict((key, tk.BooleanVar(value=True)) for key, label, view, shape in LAYERS)
        self.status = tk.StringVar(value='Connect VPN, select your MXD or SDE file, then load live feeders.')
        self.summary = tk.StringVar(value='0 feeders selected')
        self.create_ui()
        root.protocol('WM_DELETE_WINDOW', self.close)
        root.after(150, self.poll)

    def button(self, parent, text, command, **options):
        button = ttk.Button(parent, text=text, command=command, **options)
        self.busy_controls.append(button)
        return button

    def create_ui(self):
        style = ttk.Style()
        if 'clam' in style.theme_names():
            style.theme_use('clam')
        style.configure('Treeview', rowheight=25)
        style.configure('Title.TLabel', font=('Segoe UI', 18, 'bold'))
        outer = ttk.Frame(self.root, padding=14)
        outer.pack(fill='both', expand=True)
        ttk.Label(outer, text='DISCO Live Network Export', style='Title.TLabel').pack(anchor='w')
        connection = ttk.LabelFrame(outer, text='Server connection', padding=8)
        connection.pack(fill='x', pady=8)
        for row, (label, variable, kind) in enumerate([('MXD or SDE file', self.source, 'source'), ('SDE override (optional)', self.connection, 'connection')]):
            ttk.Label(connection, text=label).grid(row=row, column=0, sticky='w', padx=5, pady=3)
            entry = ttk.Entry(connection, textvariable=variable)
            entry.grid(row=row, column=1, sticky='ew', padx=5)
            self.busy_controls.append(entry)
            self.button(connection, 'Browse', lambda k=kind: self.browse(k)).grid(row=row, column=2, padx=5)
        connection.columnconfigure(1, weight=1)
        self.button(connection, 'Load / refresh live feeders', self.connect).grid(row=0, column=3, padx=8)
        self.button(connection, 'Import hierarchy workbook', self.import_hierarchy).grid(row=1, column=3, padx=8)
        tabs = ttk.Notebook(outer)
        tabs.pack(fill='both', expand=True)
        selection = ttk.Frame(tabs, padding=8)
        preview = ttk.Frame(tabs, padding=8)
        logs = ttk.Frame(tabs, padding=8)
        tabs.add(selection, text='Select and fetch')
        tabs.add(preview, text='Fetched data')
        tabs.add(logs, text='Operation log')
        self.tabs = tabs
        filters = ttk.Frame(selection)
        filters.pack(fill='x')
        self.level_boxes = {}
        for i, key in enumerate(HIERARCHY):
            ttk.Label(filters, text=key.title()).grid(row=0, column=i, sticky='w')
            box = ttk.Combobox(filters, textvariable=self.levels[key], values=['All'], state='readonly', width=24)
            box.grid(row=1, column=i, sticky='ew', padx=(0, 8), pady=4)
            box.bind('<<ComboboxSelected>>', lambda event, k=key: self.level_changed(k))
            self.level_boxes[key] = box
            filters.columnconfigure(i, weight=1)
        search = ttk.Frame(selection)
        search.pack(fill='x', pady=6)
        mode = ttk.Combobox(search, textvariable=self.search_mode, values=['All', 'ID', 'Code', 'Name'], state='readonly', width=8)
        mode.pack(side='left')
        mode.bind('<<ComboboxSelected>>', lambda event: self.render_results())
        entry = ttk.Entry(search, textvariable=self.query)
        entry.pack(side='left', fill='x', expand=True, padx=6)
        entry.bind('<KeyRelease>', lambda event: self.render_results())
        self.button(search, 'Add matching feeders', self.add_matching).pack(side='right')
        self.results = self.table(selection, ['id', 'codes', 'names', 'circle', 'division', 'subdivision', 'substation', 'mapping'], height=7)
        self.results.bind('<Double-1>', lambda event: self.add_selected())
        actions = ttk.Frame(selection)
        actions.pack(fill='x', pady=5)
        self.button(actions, 'Add selected rows', self.add_selected).pack(side='left')
        self.button(actions, 'Remove selected feeders', self.remove_selected).pack(side='left', padx=5)
        self.button(actions, 'Clear selection', self.clear_selection).pack(side='left')
        ttk.Label(actions, textvariable=self.summary).pack(side='right')
        self.selected = self.table(selection, ['id', 'codes', 'names', 'circle', 'substation'], height=4)
        manual = ttk.Frame(selection)
        manual.pack(fill='x', pady=5)
        ttk.Label(manual, text='Add IDs directly').pack(side='left')
        self.manual_ids = ttk.Entry(manual, width=35)
        self.manual_ids.pack(side='left', padx=6)
        self.busy_controls.append(self.manual_ids)
        self.button(manual, 'Add IDs', self.add_ids).pack(side='left')
        layers = ttk.LabelFrame(selection, text='Layers to fetch', padding=6)
        layers.pack(fill='x', pady=5)
        for i, (key, label, view, shape) in enumerate(LAYERS):
            control = ttk.Checkbutton(layers, text=label, variable=self.layer_vars[key])
            control.grid(row=i // 4, column=i % 4, sticky='w', padx=12, pady=3)
            self.busy_controls.append(control)
        buttons = ttk.Frame(selection)
        buttons.pack(fill='x', pady=4)
        self.button(buttons, 'Fetch selected live data', self.fetch).pack(side='left')
        self.button(buttons, 'Export fetched data as one ZIP', self.export).pack(side='left', padx=8)
        self.button(buttons, 'Cancel operation', self.cancel).pack(side='right')
        ttk.Label(preview, text='Select a layer to view up to 50 fetched records. Counts describe the stored fetch.').pack(anchor='w')
        self.counts = self.table(preview, ['layer', 'feeder', 'rows', 'finished_utc'], height=6)
        self.counts.bind('<<TreeviewSelect>>', self.show_sample)
        self.sample = self.table(preview, ['record'], height=10)
        self.fetch_info = tk.StringVar(value='Fetch data to see records here.')
        ttk.Label(preview, textvariable=self.fetch_info, wraplength=1050).pack(anchor='w', pady=5)
        self.button(preview, 'Export fetched data as one ZIP', self.export).pack(anchor='w', pady=4)
        self.button(preview, 'Open snapshot folder', self.open_snapshot).pack(anchor='w')
        self.log = tk.Text(logs, wrap='word', height=15)
        self.log.pack(fill='both', expand=True)
        self.log.configure(state='disabled')
        self.log_message('Pilot 0.1.0 ready. ArcMap can remain closed. VPN is required for live reads.')
        progress = ttk.Frame(outer)
        progress.pack(fill='x', pady=(8, 0))
        self.progress = ttk.Progressbar(progress, mode='indeterminate', length=140)
        self.progress.pack(side='right', padx=6)
        ttk.Label(progress, textvariable=self.status, wraplength=950).pack(side='left', fill='x', expand=True)

    def table(self, parent, columns, height):
        frame = ttk.Frame(parent)
        frame.pack(fill='both', expand=True, pady=3)
        tree = ttk.Treeview(frame, columns=columns, show='headings', selectmode='extended', height=height)
        for column in columns:
            tree.heading(column, text=column.replace('_', ' ').title())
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
            with gzip.open(os.path.join(STATE, 'hierarchy.json.gz'), 'wb') as handle:
                handle.write(json.dumps(rows, ensure_ascii=True).encode('utf-8'))
            self.hierarchy = rows
            self.catalog = build_catalog(self.live_rows, rows)
            # Existing basket records must be selected again after hierarchy changes.
            self.basket.clear()
            self.render_basket()
            for key in HIERARCHY:
                self.levels[key].set('All')
            self.update_filters()
            self.render_results()
            self.log_message('Imported {0} hierarchy reference entries locally.'.format(len(rows)))
            messages.showinfo('Hierarchy imported', 'Imported {0} feeder reference entries. Load live feeders or select them again.'.format(len(rows)))
        except Exception as error:
            messages.showerror('Hierarchy import failed', str(error))

    def connect(self):
        if not self.source.get().strip():
            messages.showinfo('Connection', 'Choose your FESCO MXD or SDE file first.')
            return
        self.start('catalog', {})

    def level_changed(self, key):
        index = HIERARCHY.index(key)
        for following in HIERARCHY[index + 1:]:
            self.levels[following].set('All')
        self.update_filters()
        self.render_results()

    def update_filters(self):
        for index, key in enumerate(HIERARCHY):
            parents = dict((p, self.levels[p].get()) for p in HIERARCHY[:index] if self.levels[p].get() != 'All')
            rows = filter_catalog(self.catalog, levels=parents)
            options = sorted(set(r[key] for r in rows if r.get(key)))
            self.level_boxes[key]['values'] = ['All'] + options

    def matching(self):
        levels = dict((key, variable.get()) for key, variable in self.levels.items() if variable.get() != 'All')
        return filter_catalog(self.catalog, self.query.get(), levels, self.search_mode.get())

    def render_results(self):
        for value in self.results.get_children():
            self.results.delete(value)
        for row in self.matching():
            self.results.insert('', 'end', iid=str(row['id']), values=self.display(row, ['id', 'codes', 'names'] + HIERARCHY + ['mapping']))

    def display(self, row, columns):
        return [', '.join(row.get(k, [])) if k in ('codes', 'names') else row.get(k, '') for k in columns]

    def add_selected(self):
        identities = set(int(value) for value in self.results.selection())
        self.add_rows([r for r in self.catalog if r['id'] in identities])

    def add_matching(self):
        rows = self.matching()
        if len(rows) > 30 and not messages.askyesno('Add feeders', 'Add all {0} matching feeders?'.format(len(rows))):
            return
        self.add_rows(rows)

    def add_rows(self, rows):
        if self.process:
            return
        for row in rows:
            self.basket[row['id']] = row
        self.render_basket()

    def add_ids(self):
        try:
            values = feeder_ids(self.manual_ids.get().split(','))
        except ValueError as error:
            messages.showerror('Feeder IDs', str(error))
            return
        lookup = dict((r['id'], r) for r in self.catalog)
        self.add_rows([lookup.get(i, {'id': i, 'codes': [], 'names': [], 'mapping': 'Manual ID'}) for i in values])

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
            self.selected.insert('', 'end', iid=str(identity), values=self.display(self.basket[identity], ['id', 'codes', 'names', 'circle', 'substation']))
        self.summary.set('{0} feeders selected'.format(len(self.basket)))

    def selection(self):
        return {'source': self.source.get().strip(), 'connection': self.connection.get().strip(),
                'ids': sorted(self.basket), 'layers': [key for key, label, view, shape in LAYERS if self.layer_vars[key].get()]}

    def fetch(self):
        selected = self.selection()
        if not selected['ids'] or not selected['layers']:
            messages.showinfo('Selection', 'Choose at least one feeder and one layer.')
            return
        unavailable = set(selected['layers']) - set(self.available) if self.available else set()
        if unavailable:
            messages.showerror('Unavailable layers', 'These layers were unavailable at connection check: ' + ', '.join(sorted(unavailable)))
            return
        self.snapshot = None
        self.fetch_info.set('Fetching a new selection. Export becomes available after a successful fetch.')
        selected['selection'] = dict(selected)
        selected['feeders'] = [self.basket[i] for i in sorted(self.basket)]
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
        save_json(os.path.join(STATE, 'settings.json'), {'source': self.source.get(), 'connection': self.connection.get()})
        self.request = request
        self.job = job
        self.result_path = os.path.join(job, 'result.json')
        save_json(os.path.join(job, 'request.json'), request)
        options = {}
        if os.name == 'nt':
            options['creationflags'] = 0x08000000
        try:
            self.process = subprocess.Popen([sys.executable, os.path.join(BASE, 'worker.py'), os.path.join(job, 'request.json'), self.result_path], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, **options)
        except Exception as error:
            self.process = None
            messages.showerror('Start failed', str(error))
            return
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
            response = load_json(self.result_path, {'ok': False, 'error': 'Operation stopped before completion. See the operation log.'})
            if response.get('ok') and code == 0:
                self.finished(self.request['action'], response['data'])
            else:
                error = response.get('error', 'Worker failed.')
                self.status.set('Operation failed. See the operation log.')
                self.log_message(error + '\n' + response.get('details', '') + '\n' + response.get('traceback', ''))
                messages.showerror('Operation failed', error + '\n\nDetailed log: ' + self.job)
        self.root.after(150, self.poll)

    def finished(self, action, data):
        if action == 'catalog':
            self.live_rows = data['feeders']
            self.catalog = build_catalog(self.live_rows, self.hierarchy)
            self.available = data['available']
            for key in HIERARCHY:
                self.levels[key].set('All')
            self.update_filters()
            self.render_results()
            counts = {}
            for row in self.catalog:
                counts[row['mapping']] = counts.get(row['mapping'], 0) + 1
            self.log_message('Live feeders: {0}. Hierarchy mapping: {1}'.format(len(self.catalog), counts))
            for warning in data.get('warnings', []):
                self.log_message('Connection warning: ' + warning)
            self.status.set('Loaded {0} live feeders. Search or select a hierarchy.'.format(len(self.catalog)))
            if data.get('warnings'):
                messages.showwarning('Some layers unavailable', '\n'.join(data['warnings']))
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
        elif action == 'export':
            self.status.set('Export saved: ' + data['output'])
            messages.showinfo('Export complete', 'Saved one ZIP containing {0} selected layers.\n\n{1}'.format(data['layers'], data['output']))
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
            self.process.terminate()
            self.log_message('Cancellation requested.')

    def close(self):
        if self.process:
            if not messages.askyesno('Operation running', 'Stop the running operation and close?'):
                return
            self.process.terminate()
            self.process.wait()
        self.root.destroy()


if __name__ == '__main__':
    root = tk.Tk()
    Application(root)
    root.mainloop()
