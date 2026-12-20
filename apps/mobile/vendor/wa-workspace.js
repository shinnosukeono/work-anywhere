  const connectWorkspace={base:'__WA_BASE__',id:'__WA_DEVICE_ID__'};
  // Keep projects, drafts and selections separate across devices sharing this site.
  function deviceStorage(storage){
    const prefix='wa:__WA_DEVICE_ID__:';
    return new Proxy({
      getItem(key){return storage.getItem(prefix+key)},
      setItem(key,value){storage.setItem(prefix+key,value)},
      removeItem(key){storage.removeItem(prefix+key)}
    },{
      ownKeys(){return Object.keys(storage).filter(k=>k.startsWith(prefix)).map(k=>k.slice(prefix.length))},
      getOwnPropertyDescriptor(){return {enumerable:true,configurable:true}}
    });
  }
  const deviceLocal=deviceStorage(window.localStorage),deviceSession=deviceStorage(window.sessionStorage);
