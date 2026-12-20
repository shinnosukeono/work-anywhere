  const connectWorkspace={base:'__WA_BASE__',id:'__WA_DEVICE_ID__'};
  // Keep projects, drafts and selections separate across devices sharing this site.
  function deviceStorage(storage){
    const prefix='wa:__WA_DEVICE_ID__:';
    // History is always available from the device. Keep the fast snapshots and
    // pending message text in this tab only, even if the key was remembered.
    const memory=new Map();
    const transient=key=>waTransport.encrypted&&/(?:^|:)workanywhere-(?:swr-thread|swr-projects|tracked-jobs|form-notices)(?:$|:)/.test(key);
    if(waTransport.encrypted){
      for(const k of Object.keys(storage)){
        if(k.startsWith(prefix)&&transient(k.slice(prefix.length)))storage.removeItem(k);
      }
    }
    return new Proxy({
      getItem(key){return transient(key)?memory.get(key)??null:storage.getItem(prefix+key)},
      setItem(key,value){if(transient(key))memory.set(key,String(value));else storage.setItem(prefix+key,value)},
      removeItem(key){memory.delete(key);storage.removeItem(prefix+key)}
    },{
      ownKeys(){return Object.keys(storage).filter(k=>k.startsWith(prefix)).map(k=>k.slice(prefix.length))},
      getOwnPropertyDescriptor(){return {enumerable:true,configurable:true}}
    });
  }
  const deviceLocal=deviceStorage(window.localStorage),deviceSession=deviceStorage(window.sessionStorage);
