'use strict';
// On a shared host, never clear the original workspace's storage or service worker.
// Store only non-extractable CryptoKey objects, never pairing text.
function connectPairing(id,key){
  return new Promise((resolve,reject)=>{
    const request=indexedDB.open('workanywhere-connect-pairing',1);
    request.onupgradeneeded=()=>request.result.createObjectStore('keys');
    request.onerror=request.onblocked=()=>reject(Error('无法打开密钥存储'));
    request.onsuccess=()=>{
      const db=request.result;
      try{
        const tx=db.transaction('keys',key===undefined?'readonly':'readwrite');
        const store=tx.objectStore('keys');
        const action=!id?store.clear():key===undefined?store.get(id):key===null?store.delete(id):store.put(key,id);
        tx.oncomplete=()=>{
          if(key===null){
            // Publish revocation only after IndexedDB commits. The event contains
            // no secret and also invalidates sessions that did not remember a key.
            try{localStorage.setItem('wa:forget:'+(id||'all'),crypto.randomUUID())}catch{}
          }
          resolve(action.result);
        };
        tx.onabort=()=>reject(tx.error);
      }catch(error){reject(error)}
      finally{db.close()}
    };
  });
}
async function clearConnectStorage(){
  try{await connectPairing(null,null)}catch{}
  try{
    for(const store of [localStorage,sessionStorage]){
      for(const key of Object.keys(store))if(/^wa:[a-f0-9]{24}:/.test(key))store.removeItem(key);
    }
  }catch{}
  try{
    for(const {name} of await indexedDB.databases()){
      if(/^workanywhere-(draft-assets-)?[a-f0-9]{24}$/.test(name))indexedDB.deleteDatabase(name);
    }
  }catch{}
}
