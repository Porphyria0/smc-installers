"""Bounded implementation checks. No device operation except explicit usb mode."""
import asyncio
import json
import os
from pathlib import Path
import re
import sys
import threading
import time
import unittest


class Stop(Exception):
    pass


def need(ok,code):
    if not ok:raise Stop(code)


def pack(data):
    raw=(json.dumps(data,ensure_ascii=False,indent=2)+'\n').encode('utf-8')
    need(len(raw)<=32768,'REPORT_SIZE')
    return raw


def smoke():
    for fn,code in [(lambda:pack('x'*32768),'REPORT_SIZE'),(lambda:arguments(['usb','../escape']),'MODE')]:
        try:fn()
        except Stop as e:need(str(e)==code,'WRONG_ERROR')
        else:raise Stop('MISSING_ERROR')
    need(json.loads(pack({'result':1}))['result']==1,'ROUNDTRIP')
    return {'passed':True}


def suites():
    import tests,guide_tests,review_regressions,update_tests
    suite=unittest.TestSuite(unittest.defaultTestLoader.loadTestsFromTestCase(c) for c in (
        tests.OfflineTests,guide_tests.GuideTests,review_regressions.ReviewRegressions,update_tests.UpdateTests))
    class Results(unittest.TestResult):
        def _exc_info_to_string(self,err,test):
            lines=[]
            tb=err[2]
            while tb:
                path=Path(tb.tb_frame.f_code.co_filename)
                if path.parent==Path(__file__).resolve().parent:
                    lines.append([path.name,tb.tb_lineno])
                tb=tb.tb_next
            return {'kind':err[0].__name__[:48],'frames':lines[-5:]}
    res=Results()
    suite.run(res)
    return {'passed':res.wasSuccessful() and res.testsRun>=86 and not res.skipped,'run':res.testsRun,
            'skipped':len(res.skipped),'issues':[[t.id()[:150],info] for t,info in (res.errors+res.failures)[:18]]}


def layout():
    from update_tests import check_layout
    return check_layout()


def usb():
    import core,onboarding,device
    async def check():
        serial,rows=await onboarding.scan_games()
        manifest=core.load_manifest()
        choices=[row for row in rows if onboarding.compatible(row,manifest) and row.get('UIFileSharingEnabled') is True]
        need(len(choices)==1,'USB_NO_UNIQUE_MATCH')
        row=choices[0]
        status,visible=await device.check_account_location(serial,row['CFBundleIdentifier'],manifest)
        return {'passed':status=='present','applications':len(rows),'matching_shared':len(choices),
                'version':manifest['app_version'],'build':manifest['app_build'],'files_declared':visible,
                'stat':status,'account_content_reads':0,'device_writes':0}
    async def run():
        return await asyncio.wait_for(check(),timeout=32)
    return asyncio.run(run())


def arguments(args):
    need(len(args)==2 and args[0] in ('smoke','tests','layout','usb')
         and re.fullmatch('v[1-9][0-9]?',args[1]),'MODE')
    return args


def main():
    output=os.dup(1)
    with open(os.devnull,'wb') as sink:
        os.dup2(sink.fileno(),1)
        os.dup2(sink.fileno(),2)
    timer=threading.Timer(55,os._exit,(124,))
    timer.daemon=True
    timer.start()
    try:
        action,version=arguments(sys.argv[1:])
        import build_package as builder
        builder.DEADLINE=time.monotonic()+52
        report=builder.ROOT/('VERIFY-'+action+'-'+version+'.json')
        need(not report.exists(),'TARGET_EXISTS')
        inputs=builder.freeze_inputs()
        data={'smoke':smoke,'tests':suites,'layout':layout,'usb':usb}[action]()
        need(inputs==builder.freeze_inputs(),'INPUT_CHANGED')
        with report.open('xb') as fp:fp.write(pack({'checks':data,'inputs':inputs}))
        need(data['passed'],'CHECK_FAILED')
        status='OK'
    except Stop as e:status=str(e)
    except BaseException as e:status='FAILED_'+type(e).__name__[:44]
    os.write(output,(status+'\n').encode('ascii','replace')[:64])
    os.close(output)
    os._exit(0 if status=='OK' else 1)


if __name__=='__main__':
    main()
