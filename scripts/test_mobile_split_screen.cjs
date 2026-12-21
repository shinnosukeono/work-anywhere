const fs = require('fs'), assert = require('assert');
const {chromium} = require(process.env.PLAYWRIGHT_MODULE || 'playwright');

const tid = n => '22222222-2222-4222-8222-' + String(n).padStart(12, '0');
const html = fs.readFileSync('apps/mobile/index.html', 'utf8');
const md = fs.readFileSync('apps/mobile/vendor/markdown-it.min.js', 'utf8');

(async () => {
  const browser = await chromium.launch({...(process.env.CHROME_PATH ? {executablePath: process.env.CHROME_PATH} : {}), headless: true});
  try {
    const now = Math.floor(Date.now() / 1000);
    const turnsPosted = [];
    let pauseSend, pausePaneHistory, pausePaneCatalog, pauseCatalog, pauseAccount, pauseHistory;
    const histories = {
      [tid(1)]: [{id: 'p1', role: 'user', text: '主屏问题'}, {id: 'p2', role: 'assistant', text: '主屏回复内容'},{id:'file-preview-test',role:'assistant',text:'[Preview file](notes.md)'}],
      [tid(2)]: [{id: 's1', role: 'user', text: '副屏问题'}, {id: 's2', role: 'assistant', text: '副屏对照回复'},{id:'secondary-preview-test',role:'assistant',text:'[Secondary file](secondary.md)'}],
      [tid(4)]: [{id:'fourth',role:'assistant',text:'第四会话内容'}],
      [tid(3)]: [{id: 't1', role: 'user', text: '第三会话'}, {id: 't2', role: 'assistant', text: '第三会话内容'}],
    };

    async function openPage(viewport, initFn, multi=false, touch=false, sendMode='fast') {
      const ctx = await browser.newContext({viewport,hasTouch:touch,isMobile:touch});
      const page = await ctx.newPage();
      page.setDefaultTimeout(6500);
      const errors = [];
      const avatar={user:'alice',revision:0,choice:null};
      page.on('pageerror', e => {errors.push(e.message);console.error(e.message,e.stack)});
      await page.addInitScript(() => {
        window.EventSource = class extends EventTarget {
          constructor(url) { super(); this.url = url; this.readyState = 1; }
          close() { this.readyState = 2; }
        };
        localStorage.setItem('workanywhere-provider', 'codex');
      });
      if (initFn) await page.addInitScript(initFn);
      await page.route('**/*', async route => {
        const url = new URL(route.request().url());
        const path = url.pathname;
        if (path === '/') return route.fulfill({contentType: 'text/html', body: html});
        if (path === '/assets/markdown-it.min.js') return route.fulfill({contentType: 'application/javascript', body: md});
        if (/^\/assets\/[\w.-]+\.(png|jpg)$/.test(path)) {
          const asset='apps/mobile'+path;
          if(fs.existsSync(asset))return route.fulfill({contentType:path.endsWith('.png')?'image/png':'image/jpeg',body:fs.readFileSync(asset)});
        }
        if(path.endsWith('/file'))return route.fulfill({json:{name:'notes.md',text:'# Separate file pane',markdown:true}});
        if (path === '/api/health') return route.fulfill({json: {ok: true, user: 'alice'}});
        if (path === '/api/preferences/avatar') {
          if(route.request().method()==='POST'){avatar.choice=route.request().postDataJSON().choice;avatar.revision++}
          return route.fulfill({json:avatar});
        }
        if (path === '/api/preferences') {if(pauseAccount)await pauseAccount;return route.fulfill({json: {user: 'alice', revision: 1, settings: {theme: 'gemini-light', sendMode, runningSend: 'queued', fastDelivery: 'queue'}}})}
        if (path === '/api/machines') return route.fulfill({json: {machines: [{id: '217', label: 'dev-217'}]}});
        if (path === '/api/codex/projects') {
          if(pauseCatalog)await pauseCatalog;
          if(pausePaneCatalog&&route.request().frame().parentFrame())await pausePaneCatalog;
          return route.fulfill({json: {
            provider: 'multi',
            device: 'dev-217',
            ...(multi?{machine:url.searchParams.get('machine')||'217',machines:[{id:'217',label:'dev-217'},{id:'218',label:'dev-218'}]}:{}),
            providers: [
              {id: 'codex', name: 'Codex', ready: true},
              {id: 'claude', name: 'Claude Code', ready: true},
              {id: 'gemini', name: 'Gemini', ready: true},
            ],
            projects: [{
              id: 'p-main', name: multi&&url.searchParams.get('machine')==='218'?'jev-mobile':'work-anywhere',
              provider: 'codex', root: '/w/work-anywhere',
              threads: [
                {id: tid(1), title: 'Primary thread', provider: 'codex', model: 'gpt-5.4', status: {type: 'idle'}, runtime_phase: 'idle', updated_at: now - 10},
                {id: tid(2), title: 'Secondary thread', provider: 'codex', model: 'gpt-5.4', status: {type: 'idle'}, runtime_phase: 'idle', updated_at: now - 60},
                {id:tid(4),title:'Fourth thread',provider:'codex',model:'gpt-5.4',status:{type:'idle'},runtime_phase:'idle',updated_at:now-180},
                {id: tid(3), title: 'Third thread', provider: 'codex', model: 'gpt-5.4', status: {type: 'idle'}, runtime_phase: 'idle', updated_at: now - 120},
              ],
            }],
            archived_projects: [],
            pinned_threads: [],
          }});
        }
        if (path === '/api/codex/models') return route.fulfill({json: {models: [{id: 'default', name: 'Codex 默认', provider: 'codex'}, {id: 'gpt-5.4', name: 'GPT-5.4', provider: 'codex'}]}});
        const turnMatch = path.match(/^\/api\/codex\/threads\/([0-9a-f-]+)\/turns$/);
        if (turnMatch && route.request().method() === 'POST') {
          const body = route.request().postDataJSON();
          turnsPosted.push({threadId: turnMatch[1], machine:url.searchParams.get('machine'), body});
          if (pauseSend) await pauseSend;
          histories[turnMatch[1]] = [...(histories[turnMatch[1]] || []), {id: 'u-' + turnsPosted.length, role: 'user', text: body.text}];
          return route.fulfill({status: 202, json: {job_id: 'aaaa1111bbbb2222cccc3333dddd4444', status: 'queued'}});
        }
        const histMatch = path.match(/^\/api\/codex\/threads\/([0-9a-f-]+)$/);
        if (histMatch) {
          if(pauseHistory)await pauseHistory;
          if(pausePaneHistory&&histMatch[1]===tid(2)&&route.request().frame().parentFrame())await pausePaneHistory;
          return route.fulfill({json: {messages: histories[histMatch[1]] || [], next_cursor: null, queued_instructions: []}});
        }
        return route.fulfill({json: {}});
      });
      await page.goto('https://996.oridock.com/');
      await page.waitForSelector('details.project');
      return {ctx, page, errors};
    }

    async function chooseLayout(page,layout){
      await page.click('#splitToggle');
      await page.locator('#splitMenu [data-layout="'+layout+'"]').click();
      assert(!await page.locator('#splitMenu').isVisible());
    }

    async function splitAction(page,action,owner){
      await (owner||page).locator('#splitToggle').click();
      await page.locator('#splitMenu [data-pane-action="'+action+'"]').click();
    }

    // Keep the embedded title out of the phone layout, even in a portrait-shaped pane.
    async function checkSplitHeadings(page,right){
      const rows=[];
      for(const owner of [page,right]){
        const initial=await owner.locator('#threadTitle').innerText();
        assert.equal(await owner.locator('#threadTitle').getAttribute('title'),initial);
        const geometry=await owner.locator('#primaryPane .chat-head').evaluate(head=>{
          const title=head.querySelector('#threadTitle'),project=head.querySelector('#threadProject');
          const tools=Array.from(head.querySelectorAll('#cliResumeButton,#renameThread,#pinThread,#forkThread'));
          const hidden=tools.map(button=>button.hidden),previous=title.textContent;
          try{
            tools.forEach(button=>button.hidden=false);
            title.textContent='检查分屏中很长的会话标题和设备信息'.repeat(12);
            const box=head.getBoundingClientRect(),name=title.getBoundingClientRect();
            const items=[title,project,...head.querySelectorAll('button')].filter(el=>el.offsetWidth);
            const rects=items.map(el=>el.getBoundingClientRect());
            const fits=rects.every((a,i)=>a.left>=box.left&&a.right<=box.right&&a.top>=box.top&&a.bottom<=box.bottom&&
              rects.slice(i+1).every(b=>a.right<=b.left||a.left>=b.right||a.bottom<=b.top||a.top>=b.bottom));
            return {fits,ellipsized:title.scrollWidth>title.clientWidth&&getComputedStyle(title).textOverflow==='ellipsis',
              width:name.width,lines:name.height/parseFloat(getComputedStyle(title).lineHeight),
              offsets:[name.top-box.top,project.getBoundingClientRect().top-box.top]};
          }finally{
            title.textContent=previous;
            tools.forEach((button,i)=>button.hidden=hidden[i]);
          }
        });
        assert(geometry.fits&&geometry.ellipsized&&geometry.lines===1&&geometry.width>100,JSON.stringify(geometry));
        rows.push(geometry.offsets);
      }
      assert.deepEqual(rows[0],rows[1],'titles and device labels align across split panes');
    }

    // Collapse stays in the sidebar toolbar. Only the opener uses space at the left edge.
    async function checkList(page, expanded, leftPane=page) {
      const toggle=page.locator('#sidebarToggle'), sidebar=page.locator('.sidebar');
      assert.equal(await sidebar.isVisible(),expanded);
      assert.equal(await toggle.getAttribute('aria-expanded'),String(expanded));
      assert.equal(await toggle.getAttribute('aria-label'),expanded?'收起列表':'展开列表');
      assert((await toggle.getAttribute('title')).startsWith(expanded?'收起列表':'展开列表'));
      const button=await toggle.boundingBox(), heading=await leftPane.locator('#primaryPane .chat-heading').boundingBox();
      assert(button&&button.width>=40&&button.height>=40);
      assert(button.x+button.width<=heading.x,'list toggle must not cover the left title');
      if(expanded){
        assert.equal(await page.locator('#sidebar .brand-actions #sidebarToggle').count(),1);
        const list=await sidebar.boundingBox(),settings=await page.locator('#settingsButton').boundingBox();
        assert(button.x>=settings.x+settings.width&&button.x+button.width<=list.x+list.width,'collapse is inside the sidebar, after settings');
        assert(Math.abs(button.y+button.height/2-settings.y-settings.height/2)<1,'sidebar actions share one row');
        assert(heading.x-list.x-list.width<40,'no reserved button space in chat');
      }else{
        assert(button.x>=0&&button.x<=16,'opener stays at the left edge');
      }
    }

    // A new pane can use its authenticated host's catalog and prefetched history
    // while its own background catalog/history requests are still pending.
    {
      const {ctx,page,errors}=await openPage({width:1440,height:900});
      let releaseCatalog,releaseHistory;
      try{
        await page.waitForFunction(()=>accountPreferencesUser==='alice'&&!projectBusy);
        await page.evaluate(()=>openThread(projects[0],projects[0].threads[0]));
        await page.waitForFunction(id=>cachedThreadEntry(id)?.messages.length,tid(2));
        pausePaneCatalog=new Promise(resolve=>releaseCatalog=resolve);
        pausePaneHistory=new Promise(resolve=>releaseHistory=resolve);
        await chooseLayout(page,'columns');
        await page.locator('#splitEmptyPicks .split-pick').filter({hasText:'Secondary thread'}).click();
        const right=page.frameLocator('#splitWindow');
        await right.locator('[data-message-id="s2"]').waitFor({state:'visible',timeout:2500});
        assert.equal(await right.locator('#threadTitle').innerText(),'Secondary thread');
        await right.locator('#reply').fill('type while refreshing');
        assert.equal(await page.locator('#reply').inputValue(),'');
        assert.deepEqual(errors,[]);
      }finally{
        pausePaneCatalog=null;pausePaneHistory=null;releaseCatalog?.();releaseHistory?.();await ctx.close();
      }
    }

    // Reload restores both panes from account-bound snapshots/IndexedDB before
    // slow device responses, but never displays their history before login is confirmed.
    {
      const {ctx,page,errors}=await openPage({width:1440,height:900});
      let releaseCatalog,releaseHistory,releaseAccount;
      try{
        await page.waitForFunction(()=>accountPreferencesUser==='alice'&&!projectBusy);
        await page.evaluate(()=>openThread(projects[0],projects[0].threads[0]));
        await page.waitForFunction(id=>cachedThreadEntry(id)?.messages.length,tid(2));
        await chooseLayout(page,'columns');
        await page.locator('#splitEmptyPicks .split-pick').filter({hasText:'Secondary thread'}).click();
        await page.frameLocator('#splitWindow').locator('[data-message-id="s2"]').waitFor();
        await page.evaluate(async()=>{const db=await threadDb();await new Promise(resolve=>{const tx=db.transaction('threads');tx.objectStore('threads').getAll();tx.oncomplete=resolve})});
        pauseCatalog=new Promise(resolve=>releaseCatalog=resolve);
        pauseHistory=new Promise(resolve=>releaseHistory=resolve);
        pauseAccount=new Promise(resolve=>releaseAccount=resolve);
        await page.reload();
        assert.equal(await page.locator('#messages [data-message-id]').count(),0,'no history before account confirmation');
        pauseAccount=null;releaseAccount();
        await page.locator('[data-message-id="p2"]').waitFor({state:'visible',timeout:2500});
        await page.frameLocator('#splitWindow').locator('[data-message-id="s2"]').waitFor({state:'visible',timeout:2500});
        assert.equal(await page.locator('#threadTitle').innerText(),'Primary thread');
        assert.deepEqual(errors,[]);
      }finally{
        pauseCatalog=null;pauseHistory=null;pauseAccount=null;releaseCatalog?.();releaseHistory?.();releaseAccount?.();await ctx.close();
      }
    }

    // A valid login must not adopt another account's saved catalog or fallback title.
    {
      const {ctx,page,errors}=await openPage({width:1440,height:900});
      let releaseCatalog,releaseHistory;
      try{
        await page.waitForFunction(()=>accountPreferencesUser==='alice'&&!projectBusy);
        await page.evaluate(()=>openThread(projects[0],projects[0].threads[0]));
        await page.evaluate(()=>{
          for(const name of ['workanywhere-swr-projects','workanywhere-swr-thread']){
            const key=machineKey(name),data=JSON.parse(localStorage.getItem(key));
            data.cacheUser='bob';
            if(data.thread)data.thread.title='PRIVATE BOB TITLE';
            if(data.messages)data.messages=[{id:'private-bob',role:'assistant',text:'PRIVATE BOB HISTORY'}];
            localStorage.setItem(key,JSON.stringify(data));
          }
        });
        pauseCatalog=new Promise(resolve=>releaseCatalog=resolve);
        pauseHistory=new Promise(resolve=>releaseHistory=resolve);
        await page.reload();await page.waitForFunction(()=>accountPreferencesUser==='alice'&&!preferenceBusy);
        assert.equal(await page.locator('#messages [data-message-id]').count(),0);
        assert.doesNotMatch(await page.locator('#threadTitle').innerText(),/PRIVATE BOB/);
        assert.equal(await page.evaluate(()=>selectedThread),null);
        assert.deepEqual(errors,[]);
      }finally{pauseCatalog=null;pauseHistory=null;releaseCatalog?.();releaseHistory?.();await ctx.close()}
    }

    // A slow first history response must not hide the pane's navigation controls.
    {
      const {ctx,page,errors}=await openPage({width:1440,height:900});
      let release;
      pausePaneHistory=new Promise(resolve=>release=resolve);
      try{
        await page.evaluate(()=>openThread(projects[0],projects[0].threads[0]));
        await chooseLayout(page,'columns');
        await page.locator('#splitEmptyPicks .split-pick').filter({hasText:'Secondary thread'}).click();
        const right=page.frameLocator('#splitWindow');
        await right.locator('#threadTitle').filter({hasText:'Secondary thread'}).waitFor({timeout:2500});
        await right.locator('#reply').fill('draft while history is loading');
        await page.evaluate(()=>openSplitThread(projects[0],projects[0].threads.find(t=>t.title==='Third thread')));
        await right.locator('#messages').getByText('第三会话内容',{exact:true}).waitFor({timeout:2500});
        release();pausePaneHistory=null;
        await page.waitForTimeout(100);
        assert.equal(await right.locator('#threadTitle').innerText(),'Third thread');
        assert.equal(await right.locator('#messages').getByText('副屏对照回复',{exact:true}).count(),0);
        await page.evaluate(()=>openSplitThread(projects[0],projects[0].threads.find(t=>t.title==='Secondary thread')));
        await right.locator('#messages').getByText('副屏对照回复',{exact:true}).waitFor();
        assert.equal(await right.locator('#reply').inputValue(),'draft while history is loading');
        assert.deepEqual(errors,[]);
      }finally{release();pausePaneHistory=null;await ctx.close()}
    }

    // Every leaf owns a visible text-labelled split control, including a narrow
    // embedded chat, its file viewer, and a newly created empty leaf.
    {
      const {ctx,page,errors}=await openPage({width:1180,height:1000});
      try{
        await page.evaluate(()=>openThread(projects[0],projects[0].threads[0]));
        await chooseLayout(page,'columns');
        await page.locator('#splitEmptyPicks .split-pick').filter({hasText:'Secondary thread'}).click();
        const right=page.frameLocator('#splitWindow');
        await right.locator('#messages').getByText('副屏对照回复',{exact:true}).waitFor();
        assert(await right.locator('#splitToggle span').isVisible(),'narrow pane must retain the 分屏 label');
        await right.locator('#reply').fill('keep my pane draft');
        await right.locator('#messages').getByRole('link',{name:'Secondary file',exact:true}).click();
        await right.locator('#filePreviewBody h1').waitFor();
        assert(await right.locator('html').evaluate(el=>el.classList.contains('file-preview-full')),'narrow file preview uses the whole owning pane');
        assert(await right.locator('#filePreviewSplit span').isVisible());
        await right.locator('#filePreviewSplit').click();
        await page.locator('#splitMenu [data-pane-action="add-rows"]').click();
        const leaf=await page.evaluate(()=>activePane);
        assert.notEqual(leaf,'primary');assert.notEqual(leaf,'split');
        assert.equal(await page.evaluate(id=>paneParent(id).a.id,leaf),'split','preview splits its own leaf, not the primary');
        const empty=page.locator('#pane-'+leaf);
        assert(await empty.locator('.split-toggle span').isVisible());
        await empty.locator('.split-toggle').click();
        await page.locator('#splitMenu [data-pane-action="add-columns"]').click();
        assert.equal(await page.evaluate(()=>paneLeaves().length),4);
        assert.equal(await page.evaluate(id=>paneParent(id).a.id,leaf),leaf,'an empty leaf can split itself again');
        await right.locator('#filePreviewExpand').click();
        assert(await right.locator('#splitToggle span').isVisible());
        assert.equal(await right.locator('#reply').inputValue(),'keep my pane draft');
        assert.equal(await right.locator('#threadTitle').innerText(),'Secondary thread');
        assert.deepEqual(errors,[]);
      }finally{await ctx.close()}
    }

    // The collapsed state survives reload without hiding the phone's navigation.
    {
      const {ctx,page,errors}=await openPage({width:1280,height:800});
      await checkList(page,true);
      await page.evaluate(()=>{
        applySidebarWidth(220,false);
        for(const id of ['feishuButton','sproutButton'])document.getElementById(id).hidden=false;
      });
      await checkList(page,true);
      const toggle=page.locator('#sidebarToggle');
      await toggle.press('Enter');
      await checkList(page,false);
      assert(await toggle.evaluate(el=>el===document.activeElement),'keyboard focus follows the toggle');
      await page.reload();
      await page.waitForSelector('details.project',{state:'attached'});
      await checkList(page,false);
      await page.setViewportSize({width:390,height:844});
      assert(await page.locator('.sidebar').isVisible());
      assert(!await page.locator('#sidebarToggle').isVisible());
      await page.setViewportSize({width:780,height:740});
      await checkList(page,false);
      await page.click('#sidebarToggle');
      await checkList(page,true);
      assert.deepEqual(errors,[]);
      await ctx.close();
    }

    // 1. Desktop (1440x900): sidebar resize, collapse, split toggle, quick pick, send, drag split ratio, swap, promote, Alt+Click, context menu
    {
      const {ctx, page, errors} = await openPage({width: 1440, height: 900});
      const group = page.locator('details.project').first();
      await group.locator('> summary .project-name').click();

      // Open Primary thread
      await group.locator('.thread[data-thread-id="' + tid(1) + '"]').click();
      await page.waitForSelector('[data-message-id="p2"]');

      // Drag sidebar resizer wider (+80px) and verify persistence + double-click reset to responsive default
      const sideBefore = (await page.locator('.sidebar').boundingBox()).width;
      assert(sideBefore >= 280 && sideBefore <= 440, 'default responsive sidebar width, got ' + sideBefore);
      const sideResizer = await page.locator('#sidebarResizer').boundingBox();
      await page.mouse.move(sideResizer.x + sideResizer.width / 2, sideResizer.y + 100);
      await page.mouse.down();
      await page.mouse.move(sideResizer.x + 80, sideResizer.y + 100);
      await page.mouse.up();
      const sideAfter = (await page.locator('.sidebar').boundingBox()).width;
      assert(sideAfter > sideBefore + 50, 'sidebar widened on drag: ' + sideAfter + ' vs ' + sideBefore);
      await page.locator('#sidebarResizer').dblclick();
      const sideReset = (await page.locator('.sidebar').boundingBox()).width;
      assert(Math.abs(sideReset - sideBefore) <= 2, 'dblclick resets sidebar to default: ' + sideReset + ' vs ' + sideBefore);

      // Collapse sidebar via button and expand via Ctrl+B
      await checkList(page,true);
      if(process.env.SPLIT_SHOT_DIR){
        fs.mkdirSync(process.env.SPLIT_SHOT_DIR, {recursive:true});
        await page.screenshot({path:process.env.SPLIT_SHOT_DIR+'/list.png',clip:{x:0,y:0,width:1440,height:160}});
      }
      await page.click('#sidebarToggle');
      await checkList(page,false);
      if(process.env.SPLIT_SHOT_DIR)await page.screenshot({path:process.env.SPLIT_SHOT_DIR+'/collapsed.png',clip:{x:0,y:0,width:1440,height:160}});
      await page.keyboard.press('Control+b');
      assert.equal(await page.locator('.sidebar').isVisible(), true, 'Ctrl+B expands sidebar');

      // The first click is only a choice. Canceling must not create a second pane.
      const toggle=page.locator('#splitToggle'),menu=page.locator('#splitMenu');
      await toggle.click();
      assert.equal(await toggle.getAttribute('aria-expanded'),'true');
      assert.deepEqual(await menu.locator('button:visible').allTextContents(),['向左分屏','向右分屏','向上分屏','向下分屏']);
      assert(!await page.locator('#splitPane').isVisible());
      assert.equal(await page.locator('#splitWindow').count(),0);
      assert.equal(await page.evaluate(()=>localStorage.getItem('workanywhere-split-open')),null);
      if(process.env.SPLIT_SHOT_DIR)await page.screenshot({path:process.env.SPLIT_SHOT_DIR+'/split-menu.png',animations:'disabled',clip:{x:780,y:0,width:660,height:300}});
      await page.keyboard.press('Escape');
      assert.equal(await toggle.getAttribute('aria-expanded'),'false');
      assert(await toggle.evaluate(el=>el===document.activeElement));
      await toggle.click();await page.locator('#threadTitle').click();
      assert(!await menu.isVisible());
      await chooseLayout(page,'columns');
      await page.locator('#splitPane:not(.hidden)').waitFor({state:'visible'});
      assert.equal(await page.locator('#splitEmpty').isVisible(), true);
      await page.locator('#splitEmptyPicks .split-pick', {hasText: 'Secondary thread'}).click();
      const right=page.frameLocator('#splitWindow');
      const content=()=>page.frames().find(f=>f!==page.mainFrame()&&f.url().includes('996.oridock.com'));
      await right.locator('#messages [data-message-id="s2"]').waitFor({state:'visible'});
      assert.equal(await right.locator('#threadTitle').innerText(),'Secondary thread');
      await page.locator('#reply').fill('file test left draft');await right.locator('#reply').fill('file test right draft');
      const childSrc=await page.locator('#splitWindow').getAttribute('src');
      await page.locator('#messages').getByRole('link',{name:'Preview file',exact:true}).click();
      await page.locator('#filePreviewBody h1').waitFor();assert.equal(await page.locator('#splitWindow').count(),1,'file viewer does not replace the second chat');
      assert.equal(await page.locator('#splitWindow').getAttribute('src'),childSrc);assert.equal(await right.locator('#reply').inputValue(),'file test right draft');assert.equal(await page.locator('#reply').inputValue(),'file test left draft');
      await page.click('#filePreviewClose');assert.equal(await page.locator('#splitWindow').getAttribute('src'),childSrc);assert.equal(await right.locator('#threadTitle').innerText(),'Secondary thread');
      await right.locator('#messages').getByRole('link',{name:'Secondary file',exact:true}).click();await right.locator('#filePreviewBody h1').waitFor();
      assert.equal(await right.locator('#filePreviewDialog').evaluate(el=>el.matches(':modal')),false,'desktop iframe remains non-modal even when narrow');
      assert.equal(await page.locator('#splitWindow').getAttribute('src'),childSrc);await right.locator('#filePreviewClose').click();
      await page.locator('#reply').fill('');await right.locator('#reply').fill('');

      assert.equal(await right.locator('.skeleton-list').count(),0);
      await right.locator('#messages [data-message-id="s2"]').click();
      await page.click('#settingsButton');
      await page.click('#forwardSettings');
      await right.locator('[data-message-id="s2"] .forward-select').check();
      assert(await right.locator('#forwardSelectionNext').isEnabled());
      assert(!await page.locator('#forwardSelectionBar').isVisible());
      await right.locator('#forwardSelectionCancel').click();
      await right.locator('#modelButton').click();
      await right.locator('#modelMenu').waitFor({state:'visible'});
      await page.keyboard.press('Escape');
      assert(await right.locator('#splitToggle').isVisible());
      for(const id of ['modelButton','attachmentAdd','send','reply','pinThread']){
        assert(await right.locator('#'+id).isVisible(),'missing primary control '+id);
      }
      await page.fill('#reply','unsent primary');
      await content().evaluate(id=>{permissionChoices[id]='ask'},tid(2));
      await right.locator('#reply').fill('分屏直接发消息测试');
      await right.locator('#send').click();
      await content().waitForFunction(()=>!directBusy);
      assert.equal(turnsPosted.length,1);
      assert.equal(turnsPosted[0].threadId,tid(2));
      assert.equal(turnsPosted[0].body.text,'分屏直接发消息测试');
      assert.equal(turnsPosted[0].body.model,'gpt-5.4');
      assert.equal(turnsPosted[0].body.permission,'ask');
      assert.equal(await page.inputValue('#reply'),'unsent primary');
      assert.equal(await page.evaluate(()=>sessionStorage.getItem('working996-thread')),tid(1));
      if (process.env.SPLIT_SHOT_DIR) {
        fs.mkdirSync(process.env.SPLIT_SHOT_DIR, {recursive: true});
        await page.screenshot({path: process.env.SPLIT_SHOT_DIR + '/split-desktop.png', animations: 'disabled'});
      }

      // Drag split resizer to adjust ratio, verify ratio changes, then dblclick resets ~50/50
      const pBefore = (await page.locator('#primaryPane').boundingBox()).width;
      const spResizer = await page.locator('#splitResizer').boundingBox();
      await page.mouse.move(spResizer.x + spResizer.width / 2, spResizer.y + 120);
      await page.mouse.down();
      await page.mouse.move(spResizer.x + 120, spResizer.y + 120);
      await page.mouse.up();
      const pAfter = (await page.locator('#primaryPane').boundingBox()).width;
      assert(pAfter > pBefore + 80, 'primary pane widened on split drag');
      await page.locator('#splitResizer').dblclick();
      const pReset = (await page.locator('#primaryPane').boundingBox()).width;
      const sReset = (await page.locator('#splitPane').boundingBox()).width;
      assert(Math.abs(pReset - sReset) <= 10, 'dblclick resets split 50/50: ' + pReset + ' vs ' + sReset);

      // A wide embedded chat must use its pane, even when its own viewport hits desktop breakpoints.
      for(const width of [2860, 1920, 1024, 915]){
        await page.setViewportSize({width,height:768});
        await page.evaluate(()=>new Promise(r=>requestAnimationFrame(()=>requestAnimationFrame(r))));
        await checkSplitHeadings(page,right);
        if(process.env.SPLIT_SHOT_DIR)await page.screenshot({path:process.env.SPLIT_SHOT_DIR+'/desktop-'+width+'.png',animations:'disabled'});
        await checkList(page,true);
        for(const owner of [page,right]){
          const margins=await owner.locator('#primaryPane').evaluate(pane=>{
            const history=pane.querySelector('#history'), wrap=pane.querySelector('#composerWrap');
            return {
              message:history.clientWidth-history.querySelector('.bubble.assistant').offsetWidth,
              composer:wrap.clientWidth-wrap.querySelector('.composer').offsetWidth
            };
          });
          assert.deepEqual(margins,{message:24,composer:24},'12px split gutters at '+width+'px in '+(owner===page?'main':'embedded')+' chat');
        }
        for(const control of [page.locator('#send'),right.locator('#send'),right.locator('#splitClose')]){
          const rect=await control.boundingBox();
          assert(rect&&rect.x>=0&&rect.x+rect.width<=width,'control overflows '+width+': '+JSON.stringify(rect));
        }
      }
      await right.locator('#reply').fill('unsent secondary');
      await splitAction(page,'swap',right);
      assert((await page.locator('#splitPane').boundingBox()).x<(await page.locator('#primaryPane').boundingBox()).x);
      await checkList(page,true,right);
      await right.locator('#reply').press('Control+b');
      await checkList(page,false,right);
      await right.locator('#reply').press('Meta+b');
      await checkList(page,true,right);
      await page.click('#sidebarToggle');
      await checkList(page,false,right);
      await page.click('#sidebarToggle');
      await checkList(page,true,right);
      assert.equal(await page.evaluate(()=>activePane),'split');
      await page.setViewportSize({width:1440,height:900});
      assert.equal(await right.locator('#reply').inputValue(),'unsent secondary');
      assert.equal(await page.inputValue('#reply'),'unsent primary');
      await splitAction(page,'swap',right);

      const third=group.locator('.thread[data-thread-id="'+tid(3)+'"]');
      await third.click({button:'right'});
      await page.click('#projectMenuSplit');
      await right.locator('#messages [data-message-id="t2"]').waitFor({state:'visible'});
      await splitAction(page,'promote',right);
      await page.waitForFunction(()=>!splitOpen);
      assert.equal(await page.locator('#threadTitle').innerText(),'Third thread');
      await group.locator('.thread[data-thread-id="'+tid(1)+'"]').click({modifiers:['Alt']});
      await right.locator('#messages [data-message-id="p2"]').waitFor({state:'visible'});
      await content().evaluate(id=>{
        for(const delta of ['hello ','again'])eventStream.dispatchEvent(new MessageEvent('stream',
          {data:JSON.stringify({op:'delta',thread_id:id,id:'partial',role:'assistant',delta})}));
      },tid(1));
      await right.locator('#messages [data-message-id="partial"]',{hasText:'hello again'}).waitFor();
      let resume;
      pauseSend=new Promise(r=>{resume=r});
      await right.locator('#reply').fill('send from previous thread');
      await right.locator('#send').click();
      await content().waitForFunction(()=>directBusy);
      await group.locator('.thread[data-thread-id="'+tid(2)+'"]').click();
      await right.locator('#messages [data-message-id="s2"]').waitFor({state:'visible'});
      await right.locator('#reply').fill('new draft');
      resume();pauseSend=null;
      await content().waitForFunction(()=>!directBusy);
      assert.equal(await right.locator('#reply').inputValue(),'new draft');
      assert.doesNotMatch(await right.locator('#messages').innerText(),/send from previous thread/);
      pauseSend=new Promise(r=>{resume=r});
      await right.locator('#reply').fill('resize during delivery');
      await right.locator('#send').click();
      await content().waitForFunction(()=>directBusy);
      await right.locator('#reply').fill('new draft');
      const sendingFrame=content();
      await splitAction(page,'rotate',right);
      assert(!sendingFrame.isDetached());
      assert.equal(await page.locator('#splitResizer').getAttribute('aria-orientation'),'horizontal');
      await page.setViewportSize({width:850,height:800});
      await page.waitForFunction(()=>!desktopSplit());
      assert.equal(await page.locator('#splitWindow').count(),1,'pending send must not be aborted');
      resume();pauseSend=null;
      await content().waitForFunction(()=>!directBusy);
      assert(!sendingFrame.isDetached(),'narrow view keeps the live conversation mounted');
      assert(!await page.locator('#splitToggle').isVisible());
      await page.setViewportSize({width:1280,height:800});
      await right.locator('#messages [data-message-id="s2"]').waitFor({state:'visible'});
      assert.equal(await right.locator('#reply').inputValue(),'new draft');
      await page.reload();
      await page.waitForSelector('#messages [data-message-id="t2"]');
      await right.locator('#messages [data-message-id="s2"]').waitFor({state:'visible'});
      assert.equal(await page.locator('#splitWindow').count(),1);
      await right.locator('#splitClose').click();
      await page.locator('#splitWindow').waitFor({state:'detached'});
      assert.deepEqual(errors, [], 'zero pageerrors on desktop');
      await ctx.close();
    }

    // Both split directions use the same live iframe. The measured first region
    // remains at the top or left when panes swap, including while collapsed.
    {
      const {ctx,page,errors}=await openPage({width:1440,height:900});
      const group=page.locator('#projects details.project').first();
      await group.locator('> summary .project-name').click();
      await group.locator('.thread[data-thread-id="'+tid(1)+'"]').click();
      await page.waitForSelector('[data-message-id="p2"]');
      const main=page.locator('#primaryPane'),other=page.locator('#splitPane'),bar=page.locator('#splitResizer');
      const child=page.frameLocator('#splitWindow');
      const ready=()=>child.locator('#messages [data-message-id="s2"]').waitFor();
      const checkRows=async (reversed=false)=>{
        await page.evaluate(()=>new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve))));
        const top=await (reversed?other:main).boundingBox(),bottom=await (reversed?main:other).boundingBox();
        const sep=await bar.boundingBox();
        assert.equal(await bar.getAttribute('aria-orientation'),'horizontal');
        assert.equal(top.x,bottom.x);
        assert.equal(top.width,bottom.width);
        assert.equal(top.y,0,'two visible rows use the entire height');
        assert.equal(sep.y,top.y+top.height);
        assert.equal(sep.width,top.width);
        assert.equal(bottom.y,sep.y+sep.height);
        assert(Math.abs(bottom.y+bottom.height-page.viewportSize().height)<0.1);
        if(await page.locator('.sidebar').isVisible())assert(Math.abs((await page.locator('.sidebar').boundingBox()).height-page.viewportSize().height)<0.1);
        return top.height;
      };
      await page.click('#splitToggle');
      await page.keyboard.press('ArrowDown');
      assert.equal(await page.evaluate(()=>document.activeElement.dataset.layout),'rows');
      await page.keyboard.press('Enter');
      const half=await checkRows();
      const originalSize=page.viewportSize();
      await page.setViewportSize({width:1280,height:555});
      await page.waitForFunction(()=>!autoPaneZoom&&paneTabs.hidden);
      assert.equal(await page.locator('.tile-pane:visible').count(),2,'two rows fit without a tab strip');
      await page.setViewportSize({width:1280,height:520});
      await page.waitForSelector('.pane-tabs #splitToggle');
      assert.equal(await page.locator('.tile-pane:visible').count(),1);
      await page.setViewportSize(originalSize);
      await page.waitForSelector('#primaryPane #splitToggle');
      await page.locator('#splitEmptyPicks .split-pick',{hasText:'Secondary thread'}).click();
      await ready();
      const frame=await (await page.locator('#splitWindow').elementHandle()).contentFrame();
      await page.fill('#reply','top draft');
      await child.locator('#reply').fill('bottom draft');
      await child.locator('#splitToggle').click();
      await page.getByRole('menuitem',{name:'切换为左右排列'}).click();
      assert.equal(await bar.getAttribute('aria-orientation'),'vertical');
      assert.equal(await page.evaluate(()=>activePane),'split');
      await splitAction(page,'rotate',child);await checkRows();
      assert(!frame.isDetached());
      assert.equal(await page.inputValue('#reply'),'top draft');
      assert.equal(await child.locator('#reply').inputValue(),'bottom draft');
      const rect=await bar.boundingBox();
      await page.mouse.move(rect.x+130,rect.y+3);
      await page.mouse.down();await page.mouse.move(rect.x+130,rect.y+83,{steps:4});await page.mouse.up();
      const enlarged=await checkRows();
      assert(Math.abs(enlarged-half-80)<2);
      await splitAction(page,'rotate',child);
      assert.equal(await bar.getAttribute('aria-orientation'),'vertical');
      assert(Math.abs((await main.boundingBox()).width-(await other.boundingBox()).width)<2);
      await bar.press('ArrowLeft');
      assert((await main.boundingBox()).width<(await other.boundingBox()).width);
      await splitAction(page,'rotate',child);
      assert(Math.abs(await checkRows()-enlarged)<2);
      await splitAction(page,'swap',child);
      await checkRows(true);
      await page.click('#sidebarToggle');
      await checkList(page,false,child);
      assert(Math.abs(await checkRows(true)-enlarged)<2);
      await bar.press('ArrowUp');assert(await checkRows(true)<enlarged-15);
      await bar.dblclick();assert(Math.abs(await checkRows(true)-half)<2);
      await page.click('#sidebarToggle');
      await page.setViewportSize({width:915,height:680});
      await checkRows(true);
      await checkList(page,true,child);
      for(const [owner,pane] of [[page,main],[child,other]]){
        const bounds=await pane.boundingBox(),send=await owner.locator('#send').boundingBox();
        assert(send&&send.y>=bounds.y&&send.y+send.height<=bounds.y+bounds.height);
        assert(send.x>=bounds.x&&send.x+send.width<=bounds.x+bounds.width);
        assert((await owner.locator('#history').boundingBox()).height>60);
      }
      assert(!frame.isDetached());
      assert.equal(await page.inputValue('#reply'),'top draft');
      assert.equal(await child.locator('#reply').inputValue(),'bottom draft');
      await page.setViewportSize({width:1440,height:900});
      await bar.press('ArrowDown');const saved=await checkRows(true);
      await page.reload();await ready();
      assert(Math.abs(await checkRows(true)-saved)<2);
      await child.locator('#splitClose').click();
      assert.equal((await main.boundingBox()).height,900);
      await chooseLayout(page,'rows');await ready();
      assert(Math.abs(await checkRows()-saved)<2);
      await splitAction(page,'exit');
      assert(!await page.locator('#splitPane').isVisible());
      await chooseLayout(page,'columns');await ready();
      assert.equal(await bar.getAttribute('aria-orientation'),'vertical');
      assert.deepEqual(errors,[]);
      await ctx.close();
    }

    // Recent activity and notifications must focus the existing conversation.
    // Drafts move with a session across panes, including after promotion.
    {
      const {ctx,page,errors}=await openPage({width:1320,height:830});
      const group=page.locator('#projects details.project').first();
      await group.locator('> summary .project-name').click();
      const pick=n=>group.locator('.thread[data-thread-id="'+tid(n)+'"]');
      const right=page.frameLocator('#splitWindow');
      await pick(1).click();
      await page.fill('#reply','draft A');
      await pick(2).click({modifiers:['Alt']});
      await right.locator('#reply').fill('draft B');
      await page.click('#runningSummary');
      await page.locator('#activityItems .thread[data-thread-id="'+tid(2)+'"]').click();
      await page.evaluate(id=>openFromNotification(id,''),tid(2));
      assert.equal(await page.locator('#threadTitle').innerText(),'Primary thread');
      assert.equal(await page.inputValue('#reply'),'draft A');
      assert.equal(await page.evaluate(()=>activePane),'split');
      await right.locator('#splitClose').click();
      await pick(2).click();
      assert.equal(await page.inputValue('#reply'),'draft B');
      await page.fill('#reply','new B');
      await pick(3).click();
      await pick(2).click({modifiers:['Alt']});
      await right.locator('#messages [data-message-id="s2"]').waitFor();
      assert.equal(await right.locator('#reply').inputValue(),'new B');
      await splitAction(page,'promote',right);
      await page.waitForFunction(()=>!splitOpen);
      assert.equal(await page.inputValue('#reply'),'new B');
      await chooseLayout(page,'columns');
      await pick(1).click();
      await right.locator('#messages [data-message-id="p2"]').waitFor();
      assert.equal(await right.locator('#reply').inputValue(),'draft A');
      assert.equal(await page.inputValue('#reply'),'new B');
      assert.deepEqual(errors,[]);
      await ctx.close();
    }

    // A modal in an iframe does not make the host page inert. A host navigation
    // must not rebind a confirmation or discard an in-flight request.
    for(const mode of ['confirm','fast']){
      const {ctx,page,errors}=await openPage({width:1360,height:830},null,true,false,mode);
      const group=page.locator('#projects details.project').first();
      const pick=async n=>{
        if(!await group.evaluate(e=>e.open))await group.locator('> summary .project-name').click();
        await group.locator('.thread[data-thread-id="'+tid(n)+'"]').click({modifiers:['Alt']});
      };
      const switchTo=async id=>{
        await page.click('#machineSwitch [data-machine="'+id+'"]');
        await page.waitForFunction(id=>currentMachine===id&&!projectBusy&&!!projects.length,id);
      };
      const right=page.frameLocator('#splitWindow');
      await page.waitForFunction(()=>currentMachine==='217'&&!projectBusy);
      await group.locator('> summary .project-name').click();
      await group.locator('.thread[data-thread-id="'+tid(1)+'"]').click();
      await page.fill('#reply','draft on 217');
      await pick(2);
      await right.locator('#reply').fill('send only to B on 217');
      const frame=await (await page.locator('#splitWindow').elementHandle()).contentFrame();
      const start=turnsPosted.length;
      let resume;
      pauseSend=new Promise(r=>{resume=r});
      try{
        const posted=page.waitForRequest(req=>req.method()==='POST'&&req.url().includes('/turns'));
        await right.locator('#send').click();
        if(mode==='confirm')await right.locator('#confirmDialog').waitFor();
        else await frame.waitForFunction(()=>directBusy);
        await switchTo('218');
        await pick(3);
        assert.equal(await page.evaluate(()=>splitMachine),'217');
        assert.equal(await page.evaluate(()=>splitThread.id),tid(2));
        assert(await page.locator('#splitWindow').isVisible());
        assert(!await page.locator('#splitRetry').isVisible());
        if(mode==='confirm'){
          assert.equal(turnsPosted.length,start);
          assert.match(await right.locator('#rewriteError').innerText(),/确认/);
          await right.locator('#confirmText').fill('reviewed B');
          await right.locator('#confirmSend').click();
        }
        await posted;
        await splitAction(page,'exit');
        assert(!frame.isDetached());
        assert.equal(turnsPosted.length,start+1);
        const sent=turnsPosted.at(-1);
        assert.deepEqual([sent.machine,sent.threadId,sent.body.text],['217',tid(2),mode==='confirm'?'reviewed B':'send only to B on 217']);
      }finally{resume();pauseSend=null}
      await frame.waitForFunction(()=>!directBusy&&!document.getElementById('confirmSend').disabled);
      await pick(3);
      await right.locator('#messages [data-message-id="t2"]').waitFor();
      assert.equal(await frame.evaluate(()=>currentMachine),'218');
      await switchTo('217');
      await page.locator('#primaryPane').click({position:{x:10,y:150}});
      if(!await group.evaluate(e=>e.open))await group.locator('> summary .project-name').click();
      await group.locator('.thread[data-thread-id="'+tid(1)+'"]').click();
      assert.equal(await page.inputValue('#reply'),'draft on 217');
      assert.equal(turnsPosted.length,start+1);
      assert.deepEqual(errors,[]);
      await ctx.close();
    }

    // A split may borrow space from its neighbor without replacing either live chat.
    {
      const {ctx,page,errors}=await openPage({width:1280,height:800});
      const group=page.locator('#projects details.project').first();
      await group.locator('> summary .project-name').click();
      const pick=n=>group.locator('.thread[data-thread-id="'+tid(n)+'"]').click();
      const labels=async()=>{
        await splitAction(page,'zoom',right);
        const titles=await page.locator('.pane-tab-row .pane-tab').allTextContents();
        await splitAction(page,'zoom',right);
        assert(!await page.locator('.pane-tabs').isVisible());
        return titles;
      };
      await pick(1);await page.fill('#reply','left draft');
      await chooseLayout(page,'columns');await pick(2);
      const right=page.frameLocator('#splitWindow');
      await right.locator('[data-message-id="s2"]').waitFor();
      assert.deepEqual(await labels(),['Primary thread','Secondary thread'],'new chat tab has its title before any further click');
      await pick(4);await right.locator('[data-message-id="fourth"]').waitFor();
      assert.deepEqual(await labels(),['Primary thread','Fourth thread'],'reusing a pane must not restore its previous title');
      await right.locator('#reply').fill('right draft');
      const frame=await (await page.locator('#splitWindow').elementHandle()).contentFrame();
      await splitAction(page,'add-columns',right);
      const tiles=page.locator('.tile-pane:visible');
      assert.equal(await tiles.count(),3,'three columns fit across the workspace even when one half cannot fit two');
      for(const tile of await tiles.all())assert((await tile.boundingBox()).width>=280);
      assert(!frame.isDetached());assert.equal(await frame.locator('#reply').inputValue(),'right draft');
      assert.equal(await page.inputValue('#reply'),'left draft');
      await page.locator('.tile-pane:visible').last().locator('.split-toggle:visible').click();
      await page.locator('#splitMenu [data-pane-action="add-columns"]').click();
      assert.equal(await tiles.count(),3,'reject a fourth column when the workspace cannot fit it');
      assert.deepEqual(errors,[]);await ctx.close();
    }

    // Each chat owns its corner art. An iframe's older account theme must not replace the host's choice.
    {
      const {ctx,page,errors}=await openPage({width:1280,height:820});
      const group=page.locator('#projects details.project').first();
      await group.locator('> summary .project-name').click();
      await group.locator('.thread[data-thread-id="'+tid(1)+'"]').click();
      await page.evaluate(()=>applyTheme('classic'));
      await chooseLayout(page,'columns');
      await page.locator('#splitEmptyPicks .split-pick',{hasText:'Secondary thread'}).click();
      const right=page.frameLocator('#splitWindow');
      await right.locator('[data-message-id="s2"]').waitFor();
      const checkPets=async visible=>{
        for(const owner of [page,right]){
          assert.equal(await owner.locator('#composerWrap .capy-nap').isVisible(),visible);
          const pet=await owner.locator('.capy-corner').boundingBox();
          assert.equal(!!pet,visible);
          if(!visible)continue;
          const pane=await owner.locator('#primaryPane').boundingBox();
          assert(pet.x>=pane.x&&pet.x+pet.width<=pane.x+pane.width&&pet.y>=pane.y&&pet.y+pet.height<=pane.y+pane.height,'pet stays in its own chat');
        }
      };
      await checkPets(true);
      await splitAction(page,'swap');await checkPets(true);
      await splitAction(page,'rotate');await checkPets(true);
      await page.evaluate(()=>applyBusinessMode(true));await checkPets(false);
      await page.evaluate(()=>{applyBusinessMode(false);applyTheme('orange')});await checkPets(false);
      await page.evaluate(()=>applyTheme('classic'));await checkPets(true);
      assert.deepEqual(errors,[]);await ctx.close();
    }

    // Every layout operation is reachable with mouse clicks and visible text.
    {
      const {ctx,page,errors}=await openPage({width:1440,height:1000});
      const group=page.locator('#projects details.project').first();
      await group.locator('> summary .project-name').click();
      await group.locator('.thread[data-thread-id="'+tid(1)+'"]').click();
      await page.fill('#reply','GUI primary draft');
      await chooseLayout(page,'columns');
      const toolbar=page.locator('.pane-tabs');
      const compactToggle=page.locator('#primaryPane #splitToggle');
      assert(!await toolbar.isVisible(),'no repeated tabs above two visible panes');
      assert.equal((await page.locator('#primaryPane').boundingBox()).y,0);
      assert.equal((await page.locator('#splitPane').boundingBox()).y,0);
      assert(await compactToggle.isVisible());
      assert(await page.locator('#runningSummary').isVisible());
      await compactToggle.click();
      for(const label of ['向左分屏','向右分屏','向上分屏','向下分屏','结束分屏']){
        assert(await page.getByRole('menuitem',{name:label,exact:true}).isVisible());
      }
      await page.keyboard.press('Escape');
      assert.equal(await page.evaluate(()=>document.activeElement.id),'splitToggle','Escape returns focus to layout');
      await page.setViewportSize({width:915,height:768});
      await compactToggle.locator('span').waitFor({state:'visible'});
      assert((await compactToggle.boundingBox()).width>=64,'narrow layouts keep a named split action');
      await page.setViewportSize({width:1440,height:1000});
      await compactToggle.locator('span').waitFor({state:'visible'});
      await page.locator('#splitEmptyPicks .split-pick',{hasText:'Secondary thread'}).click();
      const second=page.frameLocator('#splitWindow');
      await second.locator('#reply').fill('GUI secondary draft');
      const frame=await (await page.locator('#splitWindow').elementHandle()).contentFrame();
      await splitAction(page,'add-rows',second);
      const thirdPane=page.locator('.tile-pane:not(#primaryPane):not(#splitPane)');
      await thirdPane.locator('.split-pick',{hasText:'Third thread'}).click();
      const third=await (await thirdPane.locator('iframe').elementHandle()).contentFrame();
      await third.locator('#reply').fill('GUI third draft');
      assert(await toolbar.locator('#splitToggle').isVisible());
      assert.equal((await toolbar.boundingBox()).height,48);
      const before=await thirdPane.boundingBox();
      await splitAction(page,'zoom');
      assert.equal(await page.locator('.tile-pane:visible').count(),1);
      await splitAction(page,'zoom');
      assert.equal(await page.locator('.tile-pane:visible').count(),3);
      await splitAction(page,'swap');
      assert((await thirdPane.boundingBox()).y<before.y);
      await splitAction(page,'balance');
      assert(!frame.isDetached()&&!third.isDetached());
      await page.locator('.pane-tab-row .pane-tab').first().click();
      assert.equal(await page.evaluate(()=>activePane),'primary');
      await splitAction(page,'rotate');
      assert.equal(await page.locator('#splitResizer').getAttribute('aria-orientation'),'horizontal');
      await splitAction(page,'rotate');
      await page.setViewportSize({width:915,height:768});
      for(const button of await toolbar.locator('button').all()){
        const rect=await button.boundingBox();assert(rect.x>=0&&rect.x+rect.width<=915,'toolbar button is visible without horizontal scrolling');
      }
      if(process.env.SPLIT_SHOT_DIR)await page.screenshot({path:process.env.SPLIT_SHOT_DIR+'/gui-buttons-915.png',animations:'disabled'});
      await page.setViewportSize({width:1440,height:1000});
      for(const theme of ['gemini-light','gemini-dark']){
        await page.evaluate(theme=>applyTheme(theme),theme);
        if(process.env.SPLIT_SHOT_DIR)await page.screenshot({path:process.env.SPLIT_SHOT_DIR+'/gui-buttons-'+theme+'.png',animations:'disabled'});
      }
      await page.locator('.pane-tab-row .pane-tab').filter({hasText:'Third thread'}).click();
      await splitAction(page,'close');
      assert(third.isDetached());assert(!frame.isDetached());
      assert.equal(await page.inputValue('#reply'),'GUI primary draft');
      assert.equal(await second.locator('#reply').inputValue(),'GUI secondary draft');
      assert(!await toolbar.isVisible(),'back to two visible panes');
      await page.click('#primaryPaneClose');
      assert(await toolbar.locator('#splitToggle').isVisible(),'menu stays reachable without primary pane');
      await splitAction(page,'exit');
      assert(!await toolbar.isVisible());assert.equal(await page.locator('.pane-window').count(),0);
      assert.deepEqual(errors,[]);await ctx.close();
    }

    // A mixed tree keeps each conversation alive while splitting, resizing,
    // zooming, swapping, restoring and removing neighboring leaves.
    {
      const {ctx,page,errors}=await openPage({width:1600,height:1100});
      const group=page.locator('#projects details.project').first();
      await group.locator('> summary .project-name').click();
      const pick=n=>group.locator('.thread[data-thread-id="'+tid(n)+'"]');
      await pick(1).click();await page.fill('#reply','draft primary');
      await pick(2).click({modifiers:['Alt']});
      const right=page.frameLocator('#splitWindow');
      await right.locator('#reply').fill('draft second');
      const secondFrame=await (await page.locator('#splitWindow').elementHandle()).contentFrame();
      async function childAction(child,action){await splitAction(page,action,child)}
      await childAction(right,'add-rows');
      const thirdPane=page.locator('.tile-pane:not(#primaryPane):not(#splitPane)');
      await thirdPane.locator('.split-pick',{hasText:'Third thread'}).click();
      const thirdHandle=await thirdPane.locator('iframe').elementHandle(),thirdFrame=await thirdHandle.contentFrame();
      await thirdFrame.locator('#messages [data-message-id="t2"]').waitFor();
      await thirdFrame.locator('#reply').fill('draft third');
      await thirdFrame.locator('#messages .message-avatar').first().click();
      await page.click('#avatarPresets [data-choice="tabby"]');
      const avatar=await page.locator('#profileAvatar').evaluate(el=>getComputedStyle(el).backgroundImage);
      for(const owner of [page,right,thirdFrame]){
        assert.equal(await owner.locator('#messages .message-avatar').first().evaluate(el=>getComputedStyle(el).backgroundImage),avatar);
      }
      await page.click('#tab-general');
      await page.click('#forwardSettings');
      await thirdFrame.locator('[data-message-id="t2"] .forward-select').check();
      assert(await thirdFrame.locator('#forwardSelectionNext').isEnabled());
      assert(!await right.locator('#forwardSelectionBar').isVisible());
      assert(!await page.locator('#forwardSelectionBar').isVisible());
      await thirdFrame.locator('#forwardSelectionCancel').click();
      assert.equal(await thirdFrame.locator('#reply').inputValue(),'draft third');
      const primary=await page.locator('#primaryPane').boundingBox(),second=await page.locator('#splitPane').boundingBox(),third=await thirdPane.boundingBox();
      assert.equal(second.x,third.x);assert.equal(second.width,third.width);assert(second.y<third.y);assert(primary.x<second.x);
      assert(Math.abs(primary.height-second.height-third.height-6)<1);
      assert.equal(await page.locator('.tile-resizer:visible').count(),2);
      const divider=page.locator('.tile-resizer[data-axis="rows"]');
      const bar=await divider.boundingBox();
      await page.mouse.move(bar.x+50,bar.y+3);await page.mouse.down();await page.mouse.move(bar.x+50,bar.y+63);await page.mouse.up();
      assert((await page.locator('#splitPane').boundingBox()).height>second.height+40);
      assert.equal((await page.locator('#primaryPane').boundingBox()).width,primary.width);
      await childAction(thirdFrame,'zoom');
      assert.equal(await page.locator('.tile-pane:visible').count(),1);
      assert(!secondFrame.isDetached()&&!thirdFrame.isDetached());
      await page.click('#splitToggle');
      await page.getByRole('menuitem',{name:'还原分屏',exact:true}).click();
      assert.equal(await page.locator('.tile-pane:visible').count(),3);
      await splitAction(page,'swap',thirdFrame);
      assert((await thirdPane.boundingBox()).y<(await page.locator('#splitPane').boundingBox()).y);
      assert.equal(await right.locator('#reply').inputValue(),'draft second');
      assert.equal(await thirdFrame.locator('#reply').inputValue(),'draft third');
      await page.locator('#reply').press('Control+Alt+ArrowRight');
      assert.notEqual(await page.evaluate(()=>activePane),'primary');
      const beforeZoom=turnsPosted.length;
      await thirdFrame.locator('#reply').press('Control+Alt+Enter');
      assert.equal(turnsPosted.length,beforeZoom,'zoom shortcut must never send a draft');
      assert.equal(await page.locator('.tile-pane:visible').count(),1);
      await thirdFrame.locator('#reply').press('Control+Alt+Enter');
      assert.equal(await page.locator('.tile-pane:visible').count(),3);
      // Add a fourth pane to the left branch, then send only from that pane.
      await page.locator('#reply').click();
      await splitAction(page,'add-rows');
      const fourthPane=page.locator('.tile-pane:not(#primaryPane):not(#splitPane)').last();
      await fourthPane.locator('.split-pick',{hasText:'Fourth thread'}).click();
      const fourthFrame=await (await fourthPane.locator('iframe').elementHandle()).contentFrame();
      await fourthFrame.locator('#reply').fill('only fourth');
      const sentBefore=turnsPosted.length;let resume;
      pauseSend=new Promise(r=>resume=r);
      await fourthFrame.locator('#send').click();await fourthFrame.waitForFunction(()=>directBusy);
      await fourthFrame.locator('#splitClose').click();
      assert(!fourthFrame.isDetached(),'closing must not interrupt an accepted or pending send');
      resume();pauseSend=null;await fourthFrame.waitForFunction(()=>!directBusy);
      assert.equal(turnsPosted.length,sentBefore+1);assert.equal(turnsPosted.at(-1).threadId,tid(4));
      assert.equal(await page.inputValue('#reply'),'draft primary');
      assert.equal(await right.locator('#reply').inputValue(),'draft second');
      assert.equal(await thirdFrame.locator('#reply').inputValue(),'draft third');
      await fourthFrame.locator('#reply').fill('fourth remains');
      // A narrow window shows one usable pane, then restores the same frames.
      await page.setViewportSize({width:950,height:530});
      await page.waitForFunction(()=>autoPaneZoom);
      assert.equal(await page.locator('.tile-pane:visible').count(),1);
      assert.equal(await page.locator('.pane-tabs button[aria-pressed]').count(),4);
      await page.setViewportSize({width:1600,height:1100});
      await page.waitForFunction(()=>!autoPaneZoom);
      assert.equal(await page.locator('.tile-pane:visible').count(),4);
      assert(!secondFrame.isDetached()&&!thirdFrame.isDetached()&&!fourthFrame.isDetached());
      assert.equal(await fourthFrame.locator('#reply').inputValue(),'fourth remains');
      if(process.env.SPLIT_SHOT_DIR)await page.screenshot({path:process.env.SPLIT_SHOT_DIR+'/nested-four.png',animations:'disabled'});
      for(const theme of ['gemini-dark','classic','orange']){
        await page.evaluate(theme=>applyTheme(theme),theme);
        for(const frame of [secondFrame,thirdFrame,fourthFrame])await frame.evaluate(theme=>applyTheme(theme),theme);
        for(const frame of [page,secondFrame,thirdFrame,fourthFrame]){
          const send=await frame.locator('#send').boundingBox();assert(send&&send.width>0&&send.height>0);
        }
        if(process.env.SPLIT_SHOT_DIR)await page.screenshot({path:process.env.SPLIT_SHOT_DIR+'/nested-'+theme+'.png',animations:'disabled'});
      }
      // Closing the primary leaf expands its sibling without reloading it.
      await page.locator('#reply').click();await page.locator('#primaryPaneClose').click();
      assert(!await page.locator('#primaryPane').isVisible());assert(!fourthFrame.isDetached());
      assert.equal(await fourthFrame.locator('#reply').inputValue(),'fourth remains');
      assert.equal(await page.locator('.tile-pane:visible').count(),3);
      await page.setViewportSize({width:390,height:844});
      await page.locator('#primaryPane').waitFor({state:'visible'});
      assert(await page.locator('#primaryPane').isVisible(),'mobile still has a chat after closing the desktop primary pane');
      assert(!fourthFrame.isDetached());
      assert.equal(await page.locator('.split-toggle:visible').count(),0,'all desktop controls hide on phones');
      await page.setViewportSize({width:1600,height:1100});
      await page.waitForFunction(()=>desktopSplit());
      const saved=await page.evaluate(()=>JSON.stringify(paneTree));
      await page.evaluate(()=>{for(const key of Object.keys(localStorage))if(key.includes('workanywhere-swr-'))localStorage.removeItem(key)});
      await page.reload();
      await page.waitForFunction(()=>paneRecords.size===4&&[...paneRecords.values()].filter(p=>p.client).length===3);
      await page.waitForFunction(()=>document.querySelectorAll('.tile-pane.connected').length===3);
      assert.equal(await page.evaluate(()=>JSON.stringify(paneTree)),saved);
      assert(!await page.locator('#primaryPane').isVisible());
      assert.equal(await page.locator('.pane-window').count(),3);
      await page.evaluate(async id=>{const entry=findThread(id);await openThread(entry.project,entry.thread)},tid(1));
      assert(await page.locator('#primaryPane').isVisible(),'global navigation reuses a visible slot after the original primary was closed');
      assert.equal(await page.locator('.tile-pane:visible').count(),3);
      assert.deepEqual(errors,[]);await ctx.close();
    }

    // Clicking the header, even in an inactive frame, splits only that leaf.
    {
      const {ctx,page,errors}=await openPage({width:1740,height:1100});
      const project=page.locator('#projects details.project').first();
      await project.locator('> summary .project-name').click();
      await project.locator('.thread[data-thread-id="'+tid(1)+'"]').click();
      const primary=page.locator('#primaryPane'),second=page.locator('#splitPane');
      const menu=page.locator('#splitMenu'),direction=name=>menu.getByRole('menuitem',{name,exact:true});
      const active=()=>page.locator('.tile-pane[data-active="true"]:visible');
      const selectedPane=async()=>page.locator('#'+await active().getAttribute('id'));
      const pick=async(pane,title)=>{
        await pane.locator('.split-pick',{hasText:title}).click();
        const frame=pane.frameLocator('iframe');
        await frame.locator('#threadTitle',{hasText:title}).waitFor();
        return frame;
      };
      const toggle=owner=>owner.locator('.chat-head .split-toggle:visible');
      await page.fill('#reply','primary unchanged');
      await toggle(primary).click();await direction('向左分屏').click();
      assert((await second.boundingBox()).x<(await primary.boundingBox()).x);
      const left=await pick(second,'Secondary thread');
      await left.locator('#reply').fill('left unchanged');
      await page.click('#reply');
      await toggle(left).click();
      assert.equal(await toggle(left).getAttribute('aria-expanded'),'true');
      assert.equal(await page.evaluate(()=>activePane),'split');
      await page.keyboard.press('Escape');
      assert.equal(await toggle(left).getAttribute('aria-expanded'),'false');
      assert(await toggle(left).evaluate(e=>e===document.activeElement));
      await toggle(left).click();await toggle(left).click();
      assert(!await menu.isVisible(),'a second click in the child closes the parent menu');
      await toggle(left).click();await page.click('#reply');assert(!await menu.isVisible());
      await toggle(left).click();await direction('向上分屏').click();
      const third=await selectedPane();
      const top=await pick(third,'Third thread');
      await top.locator('#reply').fill('third unchanged');
      const untouched=await primary.boundingBox(),bottom=await second.boundingBox();
      assert((await third.boundingBox()).y<bottom.y);
      await left.locator('#reply').click();
      await toggle(top).click();await page.keyboard.press('ArrowLeft');
      assert(await direction('向左分屏').evaluate(btn=>btn===document.activeElement));
      await page.keyboard.press('Enter');
      const fourth=await selectedPane();
      assert((await fourth.boundingBox()).x<(await third.boundingBox()).x);
      assert.deepEqual(await primary.boundingBox(),untouched);
      assert.deepEqual(await second.boundingBox(),bottom);
      const fourthChat=await pick(fourth,'Fourth thread');
      await fourthChat.locator('#reply').fill('fourth unchanged');
      await toggle(primary).click();await direction('向下分屏').click();
      const fifth=await selectedPane();
      assert.equal((await fifth.boundingBox()).x,untouched.x);
      assert((await fifth.boundingBox()).y>untouched.y);
      await toggle(fifth).click();await direction('向右分屏').click();
      assert((await active().boundingBox()).x>(await fifth.boundingBox()).x);
      assert.equal(await page.locator('.tile-pane:visible').count(),6);
      assert.equal(await page.locator('.pane-window').count(),3);
      for(const [owner,draft] of [[page,'primary'],[left,'left'],[top,'third'],[fourthChat,'fourth']])
        assert.equal(await owner.locator('#reply').inputValue(),draft+' unchanged');
      await toggle(left).click();
      assert.equal(await menu.locator('.split-directions button:disabled').count(),4);
      assert(await page.locator('#splitHint').isVisible());
      await page.keyboard.press('Escape');
      if(process.env.SPLIT_SHOT_DIR)await page.screenshot({path:process.env.SPLIT_SHOT_DIR+'/directions.png',animations:'disabled'});
      // Resize before reload so a fractional split ratio cannot be mistaken for the next pane ID.
      await page.locator('#splitResizer').press('ArrowLeft');
      await page.reload();
      await page.waitForFunction(()=>document.querySelectorAll('.tile-pane.connected').length===3);
      await page.locator('.tile-empty:visible').last().locator('..').getByRole('button',{name:'关闭窗格'}).click();
      await toggle(top).click();await direction('向下分屏').click();
      assert.equal(await page.locator('.tile-pane:visible').count(),6);
      assert.equal(await page.locator('.tile-resizer:visible').count(),5);
      assert.equal(await page.evaluate(()=>new Set(paneLeaves()).size),6);
      assert.deepEqual(errors,[]);await ctx.close();
    }

    // Six leaves are allowed, and oversized/cross-account saved trees are ignored.
    {
      const {ctx,page,errors}=await openPage({width:2400,height:1800});
      await chooseLayout(page,'columns');
      await page.evaluate(()=>{setActivePane('primary');splitActivePane('rows');setActivePane('split');splitActivePane('rows');setActivePane('primary');splitActivePane('rows');setActivePane('split');splitActivePane('rows')});
      assert.equal(await page.locator('.tile-pane:visible').count(),6);
      await page.click('#splitToggle');
      for(const axis of ['columns','rows'])assert(await page.locator('[data-pane-action="add-'+axis+'"]').isDisabled());
      await page.keyboard.press('Escape');
      await page.evaluate(()=>splitActivePane('rows'));
      assert.equal(await page.locator('.tile-pane:visible').count(),6);
      await page.evaluate(()=>{
        const saved=JSON.parse(sessionStorage.getItem('workanywhere-pane-layout'));saved.user='another-user';
        saved.targets.split={id:'private-session',machine:'private-device',user:'another-user'};
        sessionStorage.setItem('workanywhere-pane-layout',JSON.stringify(saved));
      });
      await page.reload();await page.waitForSelector('details.project');
      assert.equal(await page.locator('.pane-window').count(),0);
      assert.deepEqual(errors,[]);await ctx.close();
    }

    // Mobile starts in single-pane mode even if a desktop split is saved. Opening a chat never exposes a split control.
    {
      const {ctx, page, errors} = await openPage({width: 390, height: 844}, () => {
        localStorage.setItem('workanywhere-sidebar-collapsed', '1');
        localStorage.setItem('workanywhere-split-open', '1');
      });
      assert.equal(await page.locator('.sidebar').isVisible(), true, 'mobile sidebar stays visible');
      assert.equal(await page.locator('#sidebarToggle').isVisible(), false, 'sidebarToggle hidden on mobile');
      assert.equal(await page.locator('#splitToggle').isVisible(), false, 'splitToggle hidden on mobile');
      assert(!await page.locator('#splitMenu').isVisible());
      assert.equal(await page.locator('#splitPane').isVisible(), false, 'splitPane hidden on mobile');
      const group = page.locator('details.project').first();
      await group.locator('> summary .project-name').click();
      await group.locator('.thread[data-thread-id="' + tid(1) + '"]').click();
      await page.waitForSelector('[data-message-id="p2"]');
      assert.equal(await page.locator('#back').isVisible(), true);
      assert(!await page.locator('#splitToggle').isVisible());
      assert(!await page.locator('#splitPane').isVisible());
      assert.equal(await page.locator('#splitWindow').count(),0);
      if(process.env.SPLIT_SHOT_DIR)await page.screenshot({path:process.env.SPLIT_SHOT_DIR+'/mobile.png'});
      await page.click('#back');
      assert.equal(await page.locator('.sidebar').isVisible(), true);
      assert.deepEqual(errors, [], 'zero pageerrors on mobile');
      await ctx.close();
    }

    // Identical thread IDs on two CLI machines are independent conversations.
    {
      const {ctx,page,errors}=await openPage({width:1350,height:810},null,true);
      const open=async machine=>{
        await page.waitForFunction(machine=>currentMachine===machine&&!projectBusy&&!!projects.length,machine);
        const group=page.locator('#projects details.project').first();
        if(!await group.evaluate(n=>n.open))await group.locator('> summary .project-name').click();
        return group.locator('.thread[data-thread-id="'+tid(2)+'"]');
      };
      await (await open('217')).click();
      await page.waitForSelector('#messages [data-message-id="s2"]');
      assert.equal(await page.title(),'work-anywhere');
      await page.click('#machineSwitch [data-machine="218"]');
      await (await open('218')).click({modifiers:['Alt']});
      const right=page.frameLocator('#splitWindow');
      await right.locator('#messages [data-message-id="s2"]').waitFor({state:'visible'});
      assert.equal(await page.title(),'jev-mobile','active split names the tab even with identical thread IDs');
      await page.click('#machineSwitch [data-machine="217"]');
      await page.locator('#primaryPane').click({position:{x:10,y:150}});
      await (await open('217')).click();
      await page.waitForSelector('#messages [data-message-id="s2"]');
      await page.fill('#reply','on 217');
      assert.equal(await page.title(),'work-anywhere');
      await right.locator('#reply').fill('only to 218');
      assert.equal(await page.title(),'jev-mobile');
      await page.evaluate(()=>loadProjects(true));
      assert.equal(await page.title(),'jev-mobile','a background primary refresh must not retitle the tab');
      await right.locator('#send').click();
      await page.frames().find(f=>f!==page.mainFrame()&&f.url().includes('996.oridock.com')).waitForFunction(()=>!directBusy);
      assert.equal(turnsPosted.at(-1).machine,'218');
      assert.equal(await page.inputValue('#reply'),'on 217');
      assert.equal(await page.evaluate(()=>localStorage.getItem('workanywhere-machine')),'217');
      assert.deepEqual(errors,[]);
      await ctx.close();
    }
    // Even a phone with a wide landscape viewport has no split commands.
    {
      const {ctx,page,errors}=await openPage({width:932,height:430},()=>{
        localStorage.setItem('workanywhere-split-open','1');
        localStorage.setItem('workanywhere-sidebar-collapsed','1');
      },false,true);
      assert(await page.locator('.sidebar').isVisible());
      await page.locator('details.project').first().locator('> summary .project-name').click();
      await page.locator('details.project .thread[data-thread-id="'+tid(1)+'"]').first().click();
      await page.waitForSelector('[data-message-id="p2"]');
      assert(!await page.locator('#sidebarToggle').isVisible());
      await page.click('#back');
      assert(await page.locator('.sidebar').isVisible());
      assert(!await page.locator('#splitToggle').isVisible());
      assert(!await page.evaluate(()=>desktopSplit()));
      assert.equal(await page.locator('#splitWindow').count(),0);
      assert.deepEqual(errors,[]);
      await ctx.close();
    }
    console.log('PASS: nested 2–6 panes, independent sends/drafts, resize/swap/zoom/restore, shortcuts, account/device isolation, four themes and mobile fallback');
  } finally {
    await browser.close();
  }
})().catch(e => { console.error(e); process.exitCode = 1; });
