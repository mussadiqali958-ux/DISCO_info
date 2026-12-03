from __future__ import unicode_literals
import json
import os
import shutil
import sys
import tempfile
import time
import unittest
import zipfile
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


@unittest.skipUnless(os.environ.get('DISPLAY') or os.name == 'nt', 'A display is required for GUI tests')
class GUIWorkflowTests(unittest.TestCase):
    def setUp(self):
        import app
        self.app_module = app
        self.directory = tempfile.mkdtemp()
        self.old_state = app.STATE
        app.STATE = self.directory
        self.old_pythonpath = os.environ.get('PYTHONPATH')
        os.environ['PYTHONPATH'] = os.path.join(os.path.dirname(__file__), 'fakes') + os.pathsep + os.path.dirname(os.path.dirname(__file__))
        self.notifications = []
        self.dialog_functions = {}
        for name in ('showinfo', 'showwarning', 'showerror'):
            self.dialog_functions[name] = getattr(app.messages, name)
            setattr(app.messages, name, lambda title, text, n=name: self.notifications.append((n, title, text)))
        self.root = app.tk.Tk()
        self.instance = app.Application(self.root)
        self.path = os.path.join(self.directory, 'FESCO.mxd')
        open(self.path, 'w').close()
        self.instance.source.set(self.path)
        self.root.update()
    def tearDown(self):
        if self.instance.process:
            self.instance.process.terminate()
            self.instance.process.wait()
        self.instance.close()
        self.app_module.STATE = self.old_state
        for name, function in self.dialog_functions.items():
            setattr(self.app_module.messages, name, function)
        if self.old_pythonpath is None:
            os.environ.pop('PYTHONPATH', None)
        else:
            os.environ['PYTHONPATH'] = self.old_pythonpath
        shutil.rmtree(self.directory)
    def wait_for_worker(self):
        deadline = time.time() + 15
        while self.instance.process and time.time() < deadline:
            self.root.update()
            time.sleep(0.02)
        self.root.update()
        self.assertIsNone(self.instance.process, 'Worker did not finish')
    def test_fixed_controls_and_page_scroll_at_small_high_dpi_size(self):
        for scale in (1.0, 1.5, 2.0):
            self.root.tk.call('tk', 'scaling', scale)
            self.root.geometry('800x550')
            self.root.update()
            for button in (self.instance.fetch_button, self.instance.export_button, self.instance.scope_export_button):
                self.assertTrue(button.winfo_ismapped())
                self.assertLessEqual(button.winfo_rooty() + button.winfo_height(), self.root.winfo_rooty() + self.root.winfo_height())
            canvas = self.instance.page_canvases[self.instance.tabs.select()]
            canvas.yview_moveto(0)
            self.root.update()
            before = canvas.yview()[0]
            self.root.lift()
            self.root.focus_force()
            self.root.update()
            canvas.event_generate('<MouseWheel>', delta=-120, x=10, y=10, when='now')
            self.root.update()
            self.assertGreater(canvas.yview()[0], before, 'scale={0}, bbox={1}, viewport={2}, view={3}'.format(scale, canvas.bbox('all'), canvas.winfo_height(), canvas.yview()))
    def test_button_to_subprocess_fetch_preview_export_workflow(self):
        self.instance.load_button.invoke()
        self.assertTrue(self.instance.status.get().startswith('Starting'))
        self.wait_for_worker()
        self.assertEqual(len(self.instance.catalog), 2)
        self.instance.query.set('City')
        self.instance.search_mode.set('Name')
        self.instance.render_results()
        self.assertEqual(len(self.instance.results.get_children()), 2)
        self.instance.results.selection_set('18')
        self.instance.add_selected()
        self.instance.fetch_button.invoke()
        self.wait_for_worker()
        self.assertIsNotNone(self.instance.snapshot, self.notifications)
        self.assertEqual(len(self.instance.snapshot['manifest']['layers']), 7)
        self.assertTrue(all(layer['rows'] == 2 for layer in self.instance.snapshot['manifest']['layers']))
        self.instance.counts.selection_set('ht_poles')
        self.instance.show_sample()
        self.assertEqual(len(self.instance.sample.get_children()), 2)
        output = os.path.join(self.directory, 'export.zip')
        original = self.app_module.dialogs.asksaveasfilename
        self.app_module.dialogs.asksaveasfilename = lambda **kwargs: output
        try:
            self.instance.export_button.invoke()
            self.wait_for_worker()
        finally:
            self.app_module.dialogs.asksaveasfilename = original
        self.assertTrue(os.path.exists(output), self.notifications)
        with zipfile.ZipFile(output) as archive:
            manifest = json.loads(archive.read('manifest.json').decode('utf-8'))
            self.assertEqual(len(manifest['layers']), 7)
    def test_id_fetch_without_loading_catalogue(self):
        self.instance.search_mode.set('ID')
        self.instance.query.set('18')
        self.instance.fetch_button.invoke()
        self.wait_for_worker()
        self.assertIsNotNone(self.instance.snapshot, self.notifications)
        self.assertEqual(self.instance.snapshot['manifest']['ids'], [18])
    def test_worker_failure_is_visible_in_status_and_log(self):
        self.instance.source.set(os.path.join(self.directory, 'missing.mxd'))
        self.instance.manual_ids.insert(0, '18')
        self.instance.fetch_button.invoke()
        self.wait_for_worker()
        self.assertTrue(self.instance.status.get().startswith('Failed:'))
        self.assertEqual(self.instance.tabs.index(self.instance.tabs.select()), 2)
        self.assertTrue(any(item[0] == 'showerror' for item in self.notifications))
        self.assertIn('does not exist', self.instance.log.get('1.0', 'end'))

    def test_gui_writes_settings_in_python27_text_stream(self):
        path = os.path.join(self.directory, 'settings.json')
        value = {'source': 'C:/Users/HP/Desktop/FESCO_Db.mxd', 'connection': ''}
        self.app_module.save_json(path, value)
        self.assertEqual(self.app_module.load_json(path, None), value)

    def test_pythonw_launcher_uses_python_exe_for_worker(self):
        executable = self.app_module.sys.executable
        popen = self.app_module.subprocess.Popen
        commands = []
        def capture(command, **options):
            commands.append(command)
            raise RuntimeError('Test stops before launching the process')
        self.app_module.sys.executable = os.path.join(self.directory, 'pythonw.exe')
        self.app_module.subprocess.Popen = capture
        try:
            self.instance.connect()
            self.assertEqual(commands[0][0], os.path.join(self.directory, 'python.exe'))
        finally:
            self.app_module.sys.executable = executable
            self.app_module.subprocess.Popen = popen

    def test_windows_launch_inherits_environment_for_every_action(self):
        original_popen = self.app_module.subprocess.Popen
        original_name = os.name
        captured = []
        def capture(command, **options):
            captured.append(options)
            raise OSError('Test capture stops before Windows API invocation')
        self.app_module.subprocess.Popen = capture
        os.name = 'nt'
        try:
            for action in ('catalog', 'fetch', 'export'):
                self.instance.start(action, {})
            self.assertEqual(len(captured), 3)
            for options in captured:
                self.assertNotIn('env', options)
                self.assertEqual(options['creationflags'], 0x08000000)
                self.assertEqual(options['stdin'], self.app_module.subprocess.PIPE)
                self.assertEqual(options['stdout'], self.app_module.subprocess.PIPE)
                self.assertEqual(options['stderr'], self.app_module.subprocess.STDOUT)
            self.assertIn('Start failed', self.instance.status.get())
        finally:
            self.app_module.subprocess.Popen = original_popen
            os.name = original_name

    def test_selection_change_requires_a_new_fetch(self):
        self.instance.manual_ids.insert(0, '18')
        self.instance.fetch_button.invoke()
        self.wait_for_worker()
        self.assertIsNotNone(self.instance.snapshot)
        self.instance.layer_vars['ht_lines'].set(False)
        self.instance.export_button.invoke()
        self.assertTrue(any('Selection changed' in item[1] for item in self.notifications))

    def test_export_without_fetch_and_empty_layer_selection(self):
        self.instance.export_button.invoke()
        self.assertTrue(any('Fetch required' in item[1] for item in self.notifications))
        self.instance.manual_ids.insert(0, '18')
        for variable in self.instance.layer_vars.values():
            variable.set(False)
        self.instance.fetch_button.invoke()
        self.assertIsNone(self.instance.process)
        self.assertTrue(any('Selection' in item[1] for item in self.notifications))

    def test_hierarchy_browsing_before_connection_and_preserved_on_load(self):
        primary = {'source': 'Fesco feeders 21012026', 'code': '001', 'name': 'City', 'circle': 'Circle A', 'division': 'Division A', 'subdivision': 'Subdivision A', 'substation': 'Grid A'}
        self.instance.hierarchy = [primary]
        self.instance.hierarchy_source.set(primary['source'])
        self.instance.update_filters()
        self.assertIn('Circle A', self.instance.level_boxes['circle']['values'])
        for key in ('circle', 'division', 'subdivision', 'substation'):
            self.instance.levels[key].set(primary[key])
            self.instance.level_changed(key)
        self.instance.load_button.invoke()
        self.wait_for_worker()
        self.assertEqual(self.instance.levels['substation'].get(), 'Grid A')
        self.assertEqual([r['id'] for r in self.instance.matching()], [18])
        self.assertEqual(self.instance.results.heading('substation')['text'], 'Grid')

    def test_changing_reference_source_invalidates_fetch(self):
        self.instance.manual_ids.insert(0, '18')
        self.instance.fetch_button.invoke()
        self.wait_for_worker()
        self.assertIsNotNone(self.instance.snapshot)
        self.instance.hierarchy_source.set('FID')
        self.instance.change_hierarchy_source()
        self.assertIsNone(self.instance.snapshot)
        self.assertEqual(self.instance.basket, {})

    def area_reference(self):
        from test_scope import references
        self.instance.hierarchy = references()[:2]
        self.instance.reference_catalog = []
        self.instance.hierarchy_source.set('Fesco feeders 21012026')
        self.instance.update_filters()

    def test_whole_circle_one_click_refresh_fetch_export(self):
        self.area_reference()
        self.instance.query.set('18')
        self.instance.search_mode.set('ID')
        self.instance.export_scope.set('Whole circle')
        self.instance.scope_changed()
        self.instance.levels['circle'].set('Circle A')
        self.instance.level_changed('circle')
        self.assertTrue(self.instance.level_boxes['division'].instate(['disabled']))
        output = os.path.join(self.directory, 'whole-circle.zip')
        original = self.app_module.dialogs.asksaveasfilename
        self.app_module.dialogs.asksaveasfilename = lambda **kwargs: output
        try:
            self.instance.scope_export_button.invoke()
            self.wait_for_worker()
        finally:
            self.app_module.dialogs.asksaveasfilename = original
        self.assertTrue(os.path.exists(output), self.notifications)
        with zipfile.ZipFile(output) as archive:
            manifest = json.loads(archive.read('manifest.json').decode('utf-8'))
            self.assertEqual(manifest['ids'], [18, 20])
            self.assertEqual(manifest['selection']['export_scope'], 'Whole circle')
            self.assertEqual(manifest['scope_summary']['matched_live_feeders'], 2)
            self.assertEqual(manifest['scope_summary']['unlinked_feeder_codes'], [])
            self.assertIn('hierarchy_summary.csv', archive.namelist())
            self.assertTrue(all(layer['rows'] == 3 for layer in manifest['layers']))

    def test_whole_division_fetch_selects_every_feeder(self):
        self.area_reference()
        self.instance.export_scope.set('Whole division')
        self.instance.scope_changed()
        self.instance.levels['division'].set('Division 1')
        self.instance.level_changed('division')
        self.instance.fetch_button.invoke()
        self.wait_for_worker()
        self.assertIsNotNone(self.instance.snapshot, self.notifications)
        self.assertEqual(self.instance.snapshot['manifest']['ids'], [18, 20])
        self.assertEqual(self.instance.levels['circle'].get(), 'Circle A')
        self.assertEqual(self.instance.levels['subdivision'].get(), 'All')

    def test_id_dropdown_selects_one_duplicate_named_feeder(self):
        self.area_reference()
        self.instance.load_button.invoke()
        self.wait_for_worker()
        self.instance.export_scope.set('Single feeder')
        self.instance.scope_changed()
        self.instance.manual_ids.set('City')
        self.instance.update_feeder_choices(typed=True)
        choices = self.instance.manual_ids['values']
        self.assertEqual(len(choices), 2)
        chosen = next(label for label in choices if label.startswith('20 |'))
        self.instance.manual_ids.set(chosen)
        self.instance.choose_feeder()
        self.assertEqual(sorted(self.instance.basket), [20])
        self.assertEqual(self.instance.levels['substation'].get(), 'Grid 2 [2]')
        self.instance.fetch_button.invoke()
        self.wait_for_worker()
        self.assertEqual(self.instance.snapshot['manifest']['ids'], [20])

    def test_group_export_reports_unlinked_workbook_feeders(self):
        self.area_reference()
        self.instance.hierarchy.append(dict(self.instance.hierarchy[0], code='999', name='Unlinked'))
        self.instance.export_scope.set('Whole circle')
        self.instance.scope_changed()
        self.instance.levels['circle'].set('Circle A')
        self.instance.level_changed('circle')
        self.instance.fetch_button.invoke()
        self.wait_for_worker()
        summary = self.instance.snapshot['manifest']['scope_summary']
        self.assertEqual(summary['unlinked_feeder_codes'], ['999'])
        self.assertIn('1 unlinked workbook codes', self.instance.scope_note.get())

    def test_empty_group_choice_cannot_export_everything(self):
        self.area_reference()
        self.instance.export_scope.set('Whole circle')
        self.instance.scope_changed()
        self.instance.fetch_button.invoke()
        self.assertIsNone(self.instance.process)
        self.assertTrue(any('Choose a circle' in notice[2] for notice in self.notifications))

    def test_callback_failure_is_reported(self):
        try:
            raise ValueError('Example callback failure')
        except ValueError:
            self.instance.callback_error(*sys.exc_info())
        self.assertIn('Example callback failure', self.instance.status.get())
        self.assertIn('Example callback failure', self.instance.log.get('1.0', 'end'))


if __name__ == '__main__':
    unittest.main()
