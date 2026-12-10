"""Exercise the actual console UI in Chromium with temporary accounts and policy storage."""
import os
import socket
import ssl
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
from pathlib import Path

import uvicorn
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'src'), str(ROOT / 'console/src')]
with tempfile.TemporaryDirectory() as tmp:
    sock = socket.socket()
    sock.bind(('127.0.0.1', 0))
    port = sock.getsockname()[1]
    origin = f'https://127.0.0.1:{port}'
    os.environ.update(UI_DATA=tmp, OPERATOR_POLICY_DB=tmp+'/policy.sqlite')
    import router_ui as ui
    ui.origin = origin
    ui.inventory = lambda name: [{'id':'fixture-client' if name=='clients' else 'fixture-model'}]
    password = (Path(tmp)/'initial-password').read_text().strip()
    cert, key = tmp+'/cert.pem', tmp+'/key.pem'
    subprocess.run(['openssl','req','-x509','-newkey','rsa:2048','-nodes','-days','1','-subj','/CN=localhost',
                    '-keyout',key,'-out',cert], check=True, capture_output=True)
    server = uvicorn.Server(uvicorn.Config(ui.app,ssl_keyfile=key,ssl_certfile=cert,log_level='error'))
    thread = threading.Thread(target=server.run, kwargs={'sockets':[sock]}, daemon=True)
    thread.start()
    for _ in range(200):
        if server.started:
            break
        time.sleep(.05)
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        for width,height in [(1440,900),(390,844)]:
            context = browser.new_context(viewport={'width':width,'height':height},ignore_https_errors=True)
            page = context.new_page()
            page.goto(origin+'/login')
            page.get_by_label('Username').fill('jordan')
            page.get_by_label('Password').fill(password)
            page.get_by_role('button',name='Sign in').click()
            page.get_by_role('link',name='Policy',exact=True).click()
            page.get_by_label('Daily spend warning in USD').fill('2.50')
            page.get_by_role('button',name='Preview warning').click()
            page.get_by_label('Your console password').fill(password)
            page.get_by_role('button',name='Apply revision').click()
            page.get_by_role('button',name='Preview rule').click()
            assert page.get_by_role('button',name='Test route without inference').is_visible()
            page.get_by_label('Your console password').fill(password)
            page.get_by_role('button',name='Apply revision').click()
            page.get_by_label('Restore revision').fill('0')
            page.get_by_role('button',name='Preview rollback').click()
            page.get_by_label('Your console password').fill(password)
            page.get_by_role('button',name='Apply revision').click()
            assert page.locator('tbody tr').count() == 0
            assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
            print(f'{width}x{height}: login, warning, rule, rollback, document width passed.')
            context.close()
        browser.close()
    server.should_exit = True
    thread.join(5)
