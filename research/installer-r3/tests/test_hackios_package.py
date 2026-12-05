"""Offline checks of the actual010 stack, donor OS and all deployment modes."""
from pathlib import Path
import copy,hashlib,json,plistlib,struct,tempfile,tomllib,unittest,uuid
from unittest.mock import patch
from core import load,save,digest,GIB,sha,Journal
import main,assemble,deploy,resources,ipsw_input,import_system,package_contract,rtc_clock
from test_installer import ROOT,WORK,fixture,split_userdata,RealAssemblyTests

class HackiosAssemblyTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        RealAssemblyTests.setUpClass.__func__(cls)
    @classmethod
    def tearDownClass(cls):cls.temp.cleanup()

    def test_actual010_all_modes_and_ram_preserve_exact_gpu_stack(self):
        root=self.root;p=load(ROOT/'configs/deployment-profiles.json')['hackios010']
        ref=load(ROOT/'configs/release.json');rows=[];seen=set()
        expected=tomllib.loads((ROOT/p['menu']).read_text(encoding='utf8'))['entry']
        for mode in ('fresh','reinstall','resize'):
            for ram in (6,8,12):
                with self.subTest(mode=mode,ram=ram):
                    total=64 if mode!='resize' else 128
                    before=fixture(512)
                    if mode!='fresh':before,_=split_userdata(before,total if mode=='reinstall' else 256)
                    save(root/'device/target/inventory.json',dict(ram_gib=ram));deploy.save_gpt(root,before,'before')
                    plan=main.plan_layout(root,p,total,mode);cfg=load(root/'configs/selected-layout.json')
                    self.assertFalse(plan['previous_logs_must_be_backed_up'])
                    self.assertEqual(plan['changes_gpt'],mode!='reinstall');self.assertEqual(plan['format_android'],mode!='reinstall')
                    self.assertEqual(cfg['system_windows'],load(ROOT/'configs/nabu-storage-layout.json')['system_windows'])
                    if mode=='reinstall':
                        after=deploy.saved_gpt(root,'after');self.assertEqual((before.primary,before.backup),(after.primary,after.backup))
                    ids=(cfg['data']['container_uuid'],cfg['data']['volume_uuid'])
                    self.assertNotEqual(*ids);self.assertTrue(set(ids).isdisjoint(seen));seen.update(ids)
                    save(root/'data-selected/data-image.json',dict(container_uuid=ids[0],volume_uuid=ids[1],
                        image_bytes=cfg['data']['bytes'],host_apfsck_passed=True))
                    report=assemble.build(root,p,ram,new_data=True);chain=root/'output/chain'
                    self.assertEqual(report['default_entry'],'hackios010-daily')
                    self.assertEqual(digest(chain/'EFI/Nabu16/Payloads/kernel.macho'),ref['kernel_sha256'])
                    for name in ('bootstrap.apfs','bootstrap-install.apfs'):
                        self.assertEqual(digest(chain/'EFI/Nabu16/Payloads'/name),ref['bootstrap_sha256'])
                    menu=tomllib.loads((chain/'EFI/UniXNU/unixnu.toml').read_text(encoding='utf8'))
                    self.assertEqual([e['id'] for e in menu['entry']],['hackios010-daily','hackios010-log','reset'])
                    self.assertEqual(menu['entry'][0]['args'],expected[1]['args']);self.assertEqual(menu['entry'][1]['args'],expected[0]['args'])
                    from board_ram import adt
                    props,kids=adt.parse((chain/'EFI/Nabu16/Payloads/kernel.macho.adt').read_bytes())
                    product=next(v for v,_ in kids if v['name']==b'product\0');chosen=next(v for v,_ in kids if v['name']==b'chosen\0')
                    self.assertEqual(props['model'],b'iPad7,3\0')
                    self.assertEqual(product['product-id'].hex(),'e3522edc03a133255c305fc2c4a7a32d25a0673b')
                    self.assertEqual(struct.unpack('<Q',chosen['darwinboot-memory-size'])[0],ram*GIB)
                    self.assertEqual(digest(root/'output/boot-hackios010.img'),digest(ROOT/p['boot']))
                    rows.append(dict(mode=mode,ram_gib=ram,total_gib=total,exact_kernel=True,exact_bootstrap=True,
                        donor_product='iPad7,3',target_identity=True,new_data_uuids=True,backup_old_esp_logs=False))
        save(WORK/'hackios010-matrix.json',rows)

class HackiosPackageTests(unittest.TestCase):
    def test_no_os_distribution_has_only_resource_templates(self):
        self.assertFalse(load(ROOT/'configs/release.json')['offline_system_included'])
        self.assertFalse((ROOT/'system/bundled-system.json').exists())
        self.assertFalse(list((ROOT/'system').glob('*.apfs')))
        self.assertEqual(load(ROOT/'configs/firmware.json')['product'],'iPad7,3')

    def test_manual_ipsw_and_auto_download_use_same_importer(self):
        for manual in (False,True):
            with self.subTest(manual=manual),tempfile.TemporaryDirectory(dir=WORK) as tmp:
                root=Path(tmp);(root/'tools').mkdir();cfg=load(ROOT/'configs/firmware.json')
                save(root/'configs/firmware.json',cfg);calls=[]
                chosen=root/'chosen.ipsw' if manual else None
                with patch.object(resources,'ready_resources',return_value=None),patch.object(resources,'reuse_verified_system',return_value=None),\
                     patch.object(resources.subprocess,'run',side_effect=lambda cmd,**kw:calls.append(cmd)):
                    resources.prepare(root,chosen)
                self.assertEqual([Path(cmd[3]).name for cmd in calls],
                    ['import_system.py'] if manual else ['fetch_full_ipsw.py','import_system.py'])
                expected=chosen if manual else root/cfg['directory']/'original'/cfg['url'].rsplit('/',1)[-1]
                self.assertEqual(calls[-1][-2:],['--ipsw',str(expected)])
                self.assertEqual(load(root/'resources.json')['status'],'ready')
                self.assertFalse((root/'resource-worker.lock').exists())

    def test_launch_custom_path_or_empty_download_across_rebuild_choices(self):
        import contextlib,io,runpy,sys
        for mode,selection,args in [('auto',None,[]),('reinstall','',['--rebuild']),('reinstall','1',['--rebuild']),('resize','2',['--rebuild'])]:
            for manual in (False,True):
                with self.subTest(mode=mode,selection=selection,manual=manual):
                    chosen=str(WORK/'my ipsw.ipsw') if manual else ''
                    answers=([selection] if args else [])+['','"'+chosen+'"' if manual else '']
                    calls=[];output=io.StringIO()
                    with patch.object(sys,'argv',['launch.py',*args]),patch('builtins.input',side_effect=answers),\
                         patch.object(main,'default_session',return_value=WORK/'unused-launch-fixture'),\
                         patch.object(main,'main',side_effect=lambda:calls.append(sys.argv[:])),contextlib.redirect_stdout(output):
                        runpy.run_path(str(ROOT/'installer/launch.py'),run_name='__main__')
                    self.assertEqual(len(calls),1);cmd=calls[0]
                    self.assertEqual(cmd[cmd.index('--mode')+1],mode)
                    self.assertEqual(cmd[cmd.index('--profile')+1],'hackios010')
                    self.assertEqual('--ipsw' in cmd,manual)
                    if manual:self.assertEqual(cmd[cmd.index('--ipsw')+1],chosen)
                    else:self.assertIn('自动直连下载',output.getvalue())
                    self.assertIn('本包不含 OS 与 SystemOS',output.getvalue())

    def test_010_private_esp_mount_requires_exact_installed_menu(self):
        import hackios_menu
        source=(ROOT/'artifacts/hackios010/menu.toml').read_text(encoding='utf8')
        rendered,_,_=hackios_menu.build(source)
        for text in (source,rendered):hackios_menu.verify_installed(text.encode())
        with self.assertRaisesRegex(RuntimeError,'匹配 hackios010'):
            hackios_menu.verify_installed(rendered.replace('nabu-gpu-khz=675000','nabu-gpu-khz=800000').encode())

    def test_actual_buildmanifest_selects_j207_erase_and_rejects_old_donor(self):
        raw=(ROOT/'reference/hackios010-BuildManifest.plist').read_bytes();cfg=load(ROOT/'configs/firmware.json')
        members=import_system.select_components(raw,cfg)
        self.assertEqual(members,{'OS':'096-03737-076.dmg','Cryptex1,SystemOS':'096-03936-078.dmg'})
        wrong=dict(cfg,device_class='j171ap')
        with self.assertRaises(ValueError):import_system.select_components(raw,wrong)
        wrong=dict(cfg,buildmanifest_sha256='0'*64)
        with self.assertRaises(ValueError):import_system.select_components(raw,wrong)

    def test_private_old_sessions_cannot_be_used_to_upgrade_into010(self):
        with tempfile.TemporaryDirectory(dir=WORK) as tmp:
            root=Path(tmp);save(root/'deployment-state.json',dict(profile_name='GPU365'))
            with self.assertRaisesRegex(RuntimeError,'旧版本会话'):package_contract.check_saved(root)
        self.assertEqual(package_contract.enabled(),['hackios010'])

    def test_resume_checks_010_profile_donor_images_and_layout_before_usb(self):
        with tempfile.TemporaryDirectory(dir=WORK) as tmp:
            root=Path(tmp);p=load(ROOT/'configs/deployment-profiles.json')['hackios010']
            for name in ('firmware.json','release.json'):save(root/'configs'/name,load(ROOT/'configs'/name))
            for key in ('kernel','install_bootstrap'):
                target=root/p[key];target.parent.mkdir(parents=True,exist_ok=True);target.hardlink_to(ROOT/p[key])
            save(root/'configs/selected-layout.json',load(ROOT/'configs/nabu-storage-layout.json'))
            state=dict(profile_name='hackios010',profile=p);save(root/'deployment-state.json',state)
            self.assertEqual(package_contract.check_saved(root),p)
            old_release=load(root/'configs/release.json');old_release['offline_system_included']=True
            old_release.pop('distribution_revision',None);save(root/'configs/release.json',old_release)
            self.assertEqual(package_contract.check_saved(root),p)
            bad=copy.deepcopy(state);bad['profile']['kernel']='old';save(root/'deployment-state.json',bad)
            with self.assertRaisesRegex(RuntimeError,'启动配置'):package_contract.check_saved(root)
            save(root/'deployment-state.json',state)
            cfg=load(root/'configs/selected-layout.json');cfg['system_windows'][0]['bytes']-=4096;save(root/'configs/selected-layout.json',cfg)
            with self.assertRaisesRegex(RuntimeError,'范围或摘要'):package_contract.check_saved(root)

    def test_offline_resources_hashes_bytes_and_rejects_old_cached_product(self):
        with tempfile.TemporaryDirectory(dir=WORK) as tmp:
            root=Path(tmp);cfg=dict(product='iPad7,3',build='20F66',buildmanifest_sha256='a'*64)
            save(root/'configs/firmware.json',cfg);row=dict(filename='20F66-OS.apfs',bytes=4,sha256=sha(b'test'))
            save(root/'system/transfer-files.template.json',dict(files=[row]));save(root/'system/bundled-system.json',dict(cfg,files=[row]))
            (root/'system'/row['filename']).write_bytes(b'test')
            self.assertTrue(resources.ready_resources(root)['offline_system_verified'])
            rec=load(root/'system/import-receipt.json');rec['product']='iPad7,11';save(root/'system/import-receipt.json',rec)
            with self.assertRaisesRegex(RuntimeError,'其他 OS'):resources.ready_resources(root)
            rec['product']='iPad7,3';save(root/'system/import-receipt.json',rec)
            (root/'system'/row['filename']).write_bytes(b'bad!')
            with self.assertRaisesRegex(RuntimeError,'内容不匹配'):resources.ready_resources(root)

    def test_rtc_uses_target_counter_and_host_utc_without_saved_machine_offset(self):
        base=1800000000;counter=50000000;rows=[]
        for i in range(5):rows.append(dict(host_before=base+i+.1,host_after=base+i+.3,
            rtc_before=counter+i,rtc_after=counter+i,android_utc=base+i-86400))
        self.assertEqual(rtc_clock.select(rows),base-counter)
        rows[2]['host_after']+=10
        with self.assertRaisesRegex(RuntimeError,'不稳定'):rtc_clock.select(rows)

    def test_real_selected_kernel_and_bootstrap_have_exact010_digests(self):
        release=load(ROOT/'configs/release.json');p=load(ROOT/'configs/deployment-profiles.json')['hackios010']
        self.assertEqual(digest(ROOT/p['kernel']),release['kernel_sha256'])
        self.assertEqual(digest(ROOT/p['install_bootstrap']),release['bootstrap_sha256'])
        self.assertEqual(release['kernel_sha256'],'a2614542b1f34f1c0fa6d9cacae58fa3e5ca4668ad86dd0a8a00033cf54b4e7a')
        self.assertEqual(release['bootstrap_sha256'],'acb089a5095253634003f0249249f5a49eb7b51e2d3e9684206881f3de486821')
