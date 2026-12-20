// The service worker shows a notification for every push (Safari withdraws the permission otherwise),
// quietly when the page is on screen, tagged by notice id so a repeated notice replaces itself.
const assert = require('assert');
const vm = require('vm');
const path = require('path');
const { execFileSync } = require('child_process');

const api = path.join(__dirname, '..', 'services', 'api');
const source = execFileSync(process.env.PYTHON || '/home/jghuang/anaconda3/bin/python3',
  ['-I', '-X', 'utf8', '-c', 'import sys;sys.path.insert(0,sys.argv[1]);import push;print(push.SERVICE_WORKER)', api], { encoding: 'utf8' });

async function push({ visible, notices }) {
  const handlers = {}, shown = [];
  const self = {
    location: { origin: 'https://996.oridock.com' },
    addEventListener: (type, handler) => { handlers[type] = handler; },
    skipWaiting: async () => {},
    registration: {
      pushManager: { getSubscription: async () => ({ endpoint: 'https://web.push.apple.com/abc' }) },
      showNotification: async (title, options) => { shown.push({ title, ...options }); },
    },
    clients: { matchAll: async () => (visible ? [{ visibilityState: 'visible' }] : []), claim: async () => {} },
  };
  const fetch = async () => (notices ? { ok: true, json: async () => ({ notices }) } : { ok: false });
  const context = { self, fetch, caches: {}, URL, URLSearchParams, encodeURIComponent, Response: class {} };
  vm.createContext(context);
  vm.runInContext(source, context);
  let done;
  handlers.push({ waitUntil: (promise) => { done = promise; } });
  await done;
  if (shown[0]?.data.secure) {
    const opened = [];
    self.clients.openWindow = async url => opened.push(url);
    handlers.notificationclick({notification:{data:shown[0].data,close(){}},waitUntil:p=>{done=p}});
    await done;
    assert.deepStrictEqual(opened,['/secure']);
  }
  return shown;
}

async function navigationAndAssets() {
  const handlers = {}, fetches = [], stored = [], pending = [];
  const response = {ok:true, type:'basic', redirected:false, clone(){return this},
    arrayBuffer(){throw new Error('must not buffer the response body')}};
  const cache = {match:async()=>null, put:async(req,res)=>stored.push([req.url,res])};
  const context = {URL, self:{location:{origin:'https://996.oridock.com'},
    addEventListener:(type,fn)=>handlers[type]=fn},
    caches:{open:async()=>cache}, fetch:async(req)=>{fetches.push(req.url);return response}};
  vm.createContext(context); vm.runInContext(source,context);
  for (const pathname of ['/', '/index.html', '/app', '/login']) {
    handlers.fetch({request:{method:'GET',url:'https://996.oridock.com'+pathname,mode:'navigate'},
      respondWith(){throw new Error('browser owns navigation')}});
  }
  assert.strictEqual(fetches.length,0);
  let result;
  handlers.fetch({request:{method:'GET',url:'https://996.oridock.com/assets/a.js',mode:'cors'},
    respondWith(p){result=p},waitUntil(p){pending.push(p)}});
  assert.strictEqual(await result,response);
  await Promise.all(pending);
  assert.strictEqual(fetches.length,1); assert.strictEqual(stored.length,1);
}

(async () => {
  await navigationAndAssets();
  const notice = { id: 'a1', title: '需要你批准', body: '217 · Claude · x', thread: 't1', machine: '217' };
  let shown = await push({ visible: true, notices: [notice] });
  assert.deepStrictEqual(shown.map((n) => [n.title, n.tag, n.silent, n.renotify]), [['需要你批准', 'a1', true, false]],
    'a visible page still gets a (quiet) notification');
  shown = await push({ visible: false, notices: [notice] });
  assert.deepStrictEqual(shown.map((n) => [n.tag, n.silent, n.renotify, n.data.thread]), [['a1', false, true, 't1']]);
  shown = await push({ visible: false, notices: [{kind:'secure',title:'Work Anywhere',body:'加密工作台有新动态',id:'generic'}] });
  assert.deepStrictEqual(shown.map(n=>[n.data.secure,n.data.machine,n.data.thread]),[[true,'','']]);
  shown = await push({ visible: false, notices: null });
  assert.strictEqual(shown.length, 1, 'even without notices something is shown');
  console.log('push service worker: ok');
})().catch((error) => { console.error(error); process.exit(1); });
