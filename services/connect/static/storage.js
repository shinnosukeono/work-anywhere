'use strict';
// On a shared host, never clear the original workspace's storage or service worker.
async function clearConnectStorage(){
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
