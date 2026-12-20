"""Common device-scoped workspace used by Connect and the authenticated SSH relay."""
import re

PAIRING = r"""<style>
  html[data-wa-locked] #shell{visibility:hidden}
  #waPair{position:fixed;inset:0;z-index:2147483646;background:var(--bg,#f7f8fa);color:var(--text,#253043);padding:24px;overflow:auto;display:flex}
  #waPair[hidden],#waLock[hidden]{display:none}
  #waPair form{width:min(100%,360px);margin:auto;display:grid;gap:14px;line-height:1.55;font-size:14px}
  #waPair h1{margin:0;font-size:24px;letter-spacing:-.5px}#waPair p{margin:0;overflow-wrap:anywhere}
  #waPair code{display:block;user-select:all;font-size:13px;background:#8593a21c;padding:10px;border-radius:9px;overflow-wrap:anywhere}
  #waPair input[type=password]{min-width:0;width:100%;padding:12px;font-size:16px;border:1px solid #8795a6;border-radius:10px;background:transparent;color:inherit}
  #waPair label{display:flex;gap:7px;align-items:center}
  #waPair input[type=checkbox]{height:17px;width:17px;margin:0}
  #waPair button{border:0;border-radius:10px;background:#126855;color:white;font-size:16px;font-weight:600;padding:12px;cursor:pointer}
  #waPair button:disabled{opacity:.6}
  #waPair a{justify-self:center;color:inherit;text-underline-offset:4px}
  #waPairStatus{color:#b74833}#waPairStatus:empty{display:none}
  #waLock{display:flex;align-items:center;justify-content:center;width:32px;height:32px;padding:0;border:0;background:transparent;color:#239171;cursor:pointer}
</style>
<div id="waPair" hidden role="dialog" aria-modal="true" aria-labelledby="waPairTitle">
  <form id="waPairForm" autocomplete="off">
    <h1 id="waPairTitle">解锁加密工作区</h1>
    <p>在已绑定的电脑上运行以下命令，将配对密钥粘贴到这里。手机也可以用相机扫描终端里的二维码，复制密钥。</p>
    <code id="waPairCommand">~/.local/bin/workanywhere-connect e2ee</code>
    <input id="waPairSecret" required type="password" maxlength="48" spellcheck="false" autocapitalize="none" autocomplete="off" placeholder="43 位配对密钥" aria-label="配对密钥">
    <label><input id="waRemember" type="checkbox">在这台私人设备上记住密钥</label>
    <p id="waPairStatus" role="alert"></p>
    <button type="submit">验证并解锁</button>
    <a href="__WA_BASE__/">返回我的设备</a>
  </form>
</div>
"""


def mobile(mobile_root, *, hosted=False):
    # Keep these overrides confined to the personal release. Fail on layout drift.
    page = (mobile_root / 'index.html').read_text(encoding='utf-8')
    style = (mobile_root / 'vendor/wa-personal.css').read_text(encoding='utf-8')
    if hosted:
        # Only the main site handles subscriptions and sealed inbox delivery.
        for selector in ('#inboxButton, ', '#forwardSettings, ', '#pushSettings, '):
            if style.count(selector) != 1:
                raise ValueError('Check hosted UI compatibility: ' + selector)
            style = style.replace(selector, '')
    overrides = [
        ('</head>', '<script>const hostedServices=false;</script><style>\n'
         + style + '\n</style></head>'),
        ("if(!paneHost){\n    void loadInbox();", "if(!paneHost&&hostedServices){\n    void loadInbox();"),
        ('async function loadTeamShares(silent=false){', 'async function loadTeamShares(silent=false){if(!hostedServices)return;'),
        ("if(!paneHost&&typeof navigator!=='undefined'&&'serviceWorker' in navigator){",
         "if(hostedServices&&!paneHost&&'serviceWorker' in navigator){"),
        ('async function loadRelays(){', 'async function loadRelays(){if(!hostedServices)return;'),
        ("valid(permissionChoices.default))||'full'", "valid(permissionChoices.default))||'ask'"),
        ('const available=mergedProviderInfo(primary,single);',
         "const available=mergedProviderInfo(primary,single).filter(p=>p.ready||p.status==='signed_out');"),
        ("d.username==='lipengwan267'", 'false'),
        ("d.username==='yuhao'", 'false'),
        ('https://research.oridock.com', 'https://disabled.invalid'),
    ]
    if not hosted:
        overrides.append(('async function renderPush(){', 'async function renderPush(){if(!hostedServices)return;'))
    for original, replacement in overrides:
        if original not in page:
            raise ValueError('Check personal UI compatibility: ' + original)
        page = page.replace(original, replacement)
    return page.encode()


def workbench(mobile_root, *, hosted=False):
    # Every tab addresses one immutable device, even when another tab switches devices.
    html = mobile(mobile_root, hosted=hosted).decode()
    vendor = mobile_root / 'vendor'
    page = '__WA_BASE__/d/__WA_DEVICE_ID__'
    start = html.index('  const $=id=>document.getElementById(id);')
    main = html[start:].replace('localStorage', 'deviceLocal').replace('sessionStorage', 'deviceSession')
    # A single explicit transport for fetch, native image/PDF loads and SSE.
    main = re.sub(r'\bfetch\(', 'waTransport.request(', main)
    retry = "img.src=url+(url.includes('?')?'&':'?')+'retry='+Date.now()"
    if main.count(retry) != 2:
        raise ValueError('Check image retry requests')
    main = main.replace(retry, "waTransport.image(img,url+(url.includes('?')?'&':'?')+'retry='+Date.now())")
    script = (vendor/'wa-workspace.js').read_text()
    html = html[:start] + script + '\n' + main
    link = '<a style="color:var(--accent);font-size:13px;white-space:nowrap;text-decoration:none" href="__WA_BASE__/">我的设备</a>'
    lock = ('<button type="button" id="waLock" hidden aria-label="已启用端到端加密，管理密钥" title="端到端加密">'
            '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" '
            'aria-hidden="true"><rect x="5" y="10" width="14" height="11" rx="3"/><path d="M8 10V7a4 4 0 1 1 8 0v3m-4 4v3"/></svg></button>')
    pairing = PAIRING
    storage = '<script src="__WA_BASE__/storage.js"></script>'
    if hosted:
        storage = '<script>' + (vendor/'wa-storage.js').read_text() + '</script>'
        pairing = pairing.replace('workanywhere-connect e2ee', 'workanywhere-e2ee show')
        pairing = pairing.replace('id="waPair" hidden', 'id="waPair" data-device="__WA_DEVICE_NAME__" hidden')
        pairing = pairing.replace('解锁加密工作区', '解锁设备 __WA_DEVICE_NAME__')
        pairing = pairing.replace('href="__WA_BASE__/"', 'href="/secure"')
        link = link.replace('href="__WA_BASE__/"', 'href="/secure"').replace('我的设备', '__WA_DEVICE_NAME__ ▾')
    unlock = (vendor/'wa-transport.js').read_text() + (vendor/'wa-unlock.js').read_text()
    overrides = [
        ("<script>\n  window.waBootRecovery?.started();",
         pairing+'<script id="waWorkspace" type="text/plain">\n  window.waBootRecovery?.started();'),
        ("  window.waBootRecovery?.ready();\n</script>",
         "  window.waBootRecovery?.ready();\n</script>\n<script>"+unlock+"</script>"),
        ("new EventSource(machineUrl(", "new waTransport.Events(machineUrl("),
        ("img.src=context.downloadUrl;", "waTransport.image(img,context.downloadUrl);"),
        ("img.src=url;open.append(img);", "waTransport.image(img,url);open.append(img);"),
        ("await response.body?.cancel();const frame=document.createElement('iframe');",
         """if(waTransport.encrypted){
          if(response.headers.get('content-type')!=='application/pdf')throw Error('PDF 暂不可读取');
          const blob=await response.blob();
          if(version!==filePreviewVersion||!filePreviewCurrent(context))return;
          context.objectUrl=URL.createObjectURL(blob);
        }else await response.body?.cancel();
        const frame=document.createElement('iframe');"""),
        ("frame.src=url;body.replaceChildren(frame);", "frame.src=context.objectUrl||url;body.replaceChildren(frame);"),
        ("(await read('/api/devices')).devices.filter(d=>", "(await read('/api/devices')).devices.filter(d=>"
         "(waTransport.encrypted?(d.encrypted===true||d.encrypted===1):!d.encrypted)&&"),
        ("function machineUrl(path,id=currentMachine){return ",
         "function machineUrl(path,id=currentMachine){return (path.startsWith('/api/codex/')||path==='/api/preferences'||path==='/api/sidebar'?'"
         +page+"':'__WA_BASE__') + ("),
        ("+'machine='+encodeURIComponent(id):path}", "+'machine='+encodeURIComponent(id):path)}"),
        ("frame.src='/';", "frame.src='"+page+"';"),
        ("waTransport.request('/api/auth/session',", "waTransport.request('__WA_BASE__/api/auth/session',"),
        ("eventStream?.close();authRedirecting=true;", "eventStream?.close();authRedirecting=true;await clearConnectStorage();"),
        ('</head>', storage+'</head>'),
        ('href="/manifest.webmanifest"', 'href="__WA_BASE__/manifest.webmanifest"'),
        ("'workanywhere-draft-assets'", "'workanywhere-draft-assets-__WA_DEVICE_ID__'"),
        ("indexedDB.open('workanywhere',", "indexedDB.open('workanywhere-__WA_DEVICE_ID__',"),
        ("indexedDB.deleteDatabase('workanywhere')", "indexedDB.deleteDatabase('workanywhere-__WA_DEVICE_ID__')"),
        ('<button id="settingsButton"', lock+link+'<button id="settingsButton"')
    ]
    for before, after in overrides:
        if html.count(before) != 1:
            raise ValueError('Check connected workspace compatibility: ' + before)
        html = html.replace(before, after)
    return html.replace('/assets/', '__WA_BASE__/assets/').replace(
        "location.replace('/login')", "location.replace('__WA_BASE__/login')")
