"use strict";
(() => {
  const root=document.documentElement;
  const safeStorage={
    get(key){try{return localStorage.getItem(key);}catch{return null;}},
    set(key,value){try{localStorage.setItem(key,value);}catch{}},
    remove(key){try{safeStorage.remove(key);}catch{}}
  };
  const savedTheme=safeStorage.get("openTransferTheme");
  if(savedTheme==="dark" || savedTheme==="light") root.dataset.theme=savedTheme;
  const $=(selector,scope=document)=>scope.querySelector(selector);
  const $$=(selector,scope=document)=>Array.from(scope.querySelectorAll(selector));
  const menu=$("[data-menu]"), scrim=$("[data-close-menu]"), shell=$(".shell");
  function toggleMenu(force) {
    if(!shell) return;
    const opened=typeof force==="boolean"?force:!shell.classList.contains("menu-open");
    shell.classList.toggle("menu-open",opened);
    if(menu) menu.setAttribute("aria-expanded",String(opened));
  }
  menu?.addEventListener("click",()=>toggleMenu());
  scrim?.addEventListener("click",()=>toggleMenu(false));
  document.addEventListener("keydown",event=>{if(event.key==="Escape") toggleMenu(false);});
  $("[data-theme-button]")?.addEventListener("click",()=>{
    const dark=root.dataset.theme==="dark";
    root.dataset.theme=dark?"light":"dark";
    safeStorage.set("openTransferTheme",root.dataset.theme);
  });
  $$("[data-confirm]").forEach(button=>button.addEventListener("click",event=>{
    if(!window.confirm(button.dataset.confirm||"¿Confirmar acción?"))event.preventDefault();
  }));
  // Keep the intended subject ID aligned with user/group selection.
  $('form:has([data-subject-select])').forEach(form=>{
    const subject=$('select[name="subject"]',form);
    const user=$('[data-subject-select="user"]',form);
    const group=$('[data-subject-select="group"]',form);
    if(!subject || !user || !group)return;
    const sync=()=>{
      const useGroup=subject.value==="group";
      user.disabled=useGroup;
      user.name=useGroup?"":"subject_id";
      group.disabled=!useGroup;
      group.name=useGroup?"subject_id":"";
      user.closest("label").hidden=useGroup;
      group.closest("label").hidden=!useGroup;
    };
    subject.addEventListener("change",sync);
    sync();
  });
  $("[data-copy]").forEach(button=>button.addEventListener("click",async()=>{
    const url=new URL(button.dataset.copy,window.location.origin).href;
    try{await navigator.clipboard.writeText(url);button.textContent="Copiado";}catch{window.prompt("Copia este enlace:",url);}
  }));
  const all=$("[data-select-all]");
  all?.addEventListener("change",()=>$$('input[form="bundle"][name="fid"]').forEach(el=>{el.checked=all.checked;}));
  $$("[data-dropzone]").forEach(zone=>{
    const input=$("input[type=file]",zone);
    ["dragenter","dragover"].forEach(type=>zone.addEventListener(type,event=>{event.preventDefault();zone.classList.add("is-dragging");}));
    ["dragleave","drop"].forEach(type=>zone.addEventListener(type,event=>{event.preventDefault();zone.classList.remove("is-dragging");}));
    zone.addEventListener("drop",event=>{
      const files=event.dataTransfer?.files;
      if(files?.length && input){input.files=files; const title=$("strong",zone); if(title)title.textContent=files.length+" archivo(s) listos";}
    });
    input?.addEventListener("change",()=>{const title=$("strong",zone);if(title&&input.files.length)title.textContent=input.files.length+" archivo(s) seleccionados";});
  });
  // Transfers above 8 MiB use resumable 2 MiB chunks. Short files retain the legacy form.
  $('form[data-upload][data-resumable]').forEach(form=>{
    form.addEventListener("submit",async event=>{
      const fileInput=$('input[type="file"]',form), files=Array.from(fileInput?.files||[]);
      if(!files.some(file=>file.size>8*1024*1024))return;
      event.preventDefault();
      event.stopImmediatePropagation();
      const button=$('button[type="submit"],button:not([type])',form);
      if(!button || button.disabled)return;
      const csrf=$('input[name="csrf"]',form)?.value;
      const folder=$('input[name="folder"]',form)?.value||"";
      const progress=$("[data-progress]",form),status=$("[data-status]",form);
      button.disabled=true;
      if(progress){progress.hidden=false;progress.value=0;}
      try{
        let completeBytes=0;
        const totalBytes=files.reduce((sum,file)=>sum+file.size,0);
        const api=async(url,data)=>{
          const response=await fetch(url,{method:"POST",body:data,credentials:"same-origin"});
          const json=await response.json().catch(()=>({error:"Error del servidor "+response.status}));
          if(!response.ok)throw Error(json.error||json.description||"HTTP "+response.status);
          return json;
        };
        for(const file of files){
          if(file.size===0){
            const empty=new FormData();
            empty.append("csrf",csrf);
            empty.append("folder",folder);
            empty.append("file",file,file.name);
            const response=await fetch("/upload",{method:"POST",body:empty,credentials:"same-origin"});
            if(!response.ok)throw Error("No se pudo subir el archivo vacío.");
            continue;
          }
          const key="ot-resume:"+[file.name,file.size,file.lastModified,folder].join(":");
          let upload=null;
          const previous=safeStorage.get(key);
          if(previous){
            try{
              const response=await fetch("/uploads/"+previous+"/status",{credentials:"same-origin"});
              if(response.ok){
                const found=await response.json();
                if(found.filename===file.name&&found.size===file.size&&found.folder===folder)upload=found;
              }
            }catch{}
          }
          if(!upload){
            const formData=new FormData();
            formData.append("csrf",csrf);
            formData.append("filename",file.name);
            formData.append("size",String(file.size));
            formData.append("folder",folder);
            upload=await api("/uploads/start",formData);
            safeStorage.set(key,upload.id);
          }
          let offset=upload.offset;
          while(offset<file.size){
            const end=Math.min(offset+2*1024*1024,file.size);
            const chunk=new FormData();
            chunk.append("csrf",csrf);
            chunk.append("offset",String(offset));
            chunk.append("chunk",file.slice(offset,end),"chunk.bin");
            const response=await api("/uploads/"+upload.id+"/chunk",chunk);
            offset=response.offset;
            if(progress)progress.value=100*(completeBytes+offset)/totalBytes;
            if(status)status.textContent=file.name+" · "+Math.floor(100*(completeBytes+offset)/totalBytes)+"%";
            if(response.complete){localStorage.removeItem(key);break;}
          }
          completeBytes+=file.size;
        }
        if(status)status.textContent="Subida completada. Actualizando archivos…";
        window.location.assign("/");
      }catch(error){
        if(status)status.textContent="Subida pausada: "+error.message+". Vuelve a seleccionar los archivos para reanudar.";
        button.disabled=false;
      }
    });
  });
  $("form[data-upload]").forEach(form=>{
    form.addEventListener("submit",event=>{
      if(!window.XMLHttpRequest)return;
      event.preventDefault();
      const button=$('button[type="submit"],button:not([type])',form);
      if(!button||button.disabled)return;
      const progress=$("[data-progress]",form), status=$("[data-status]",form);
      const xhr=new XMLHttpRequest();
      button.disabled=true;
      if(progress){progress.hidden=false;progress.value=0;}
      if(status)status.textContent="Preparando la subida…";
      xhr.open("POST",form.action||window.location.href);
      xhr.upload.onprogress=e=>{
        if(e.lengthComputable){const pct=Math.floor((e.loaded/e.total)*100);
          if(progress)progress.value=pct;
          if(status)status.textContent=pct+"% enviado";
        }
      };
      xhr.onload=()=>{
        if(xhr.status>=200&&xhr.status<300){
          const url=xhr.responseURL||window.location.href;
          if(new URL(form.action,window.location.href).pathname==="/upload"){window.location.assign(url);}
          else {if(status)status.textContent="Archivos recibidos correctamente.";form.reset();button.disabled=false;}
        }else{if(status)status.textContent="No se ha podido subir (HTTP "+xhr.status+"). Comprueba permisos, contraseña o tamaño.";button.disabled=false;}
      };
      xhr.onerror=xhr.onabort=()=>{if(status)status.textContent="Conexión interrumpida. Comprueba el resultado antes de repetir.";button.disabled=false;};
      xhr.send(new FormData(form));
    });
  });
})();
