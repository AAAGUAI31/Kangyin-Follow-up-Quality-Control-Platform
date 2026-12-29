(async()=>{
  'use strict';
  const api=FollowupAPI,$=id=>document.getElementById(id);
  api.useRole('staff');
  const directory=await api.request('/staff/directory');
  const deviceId=localStorage.getItem('followup_device_v2')||(crypto.randomUUID?.()||Array.from(crypto.getRandomValues(new Uint8Array(16)),n=>n.toString(16).padStart(2,'0')).join(''));
  localStorage.setItem('followup_device_v2',deviceId);
  const pendingKey=id=>'followup_pending_v2_'+id;
  let mode='patient',tasks=[],doctor=null,chosen=new Set(),creating=false,active=null,meta=null,recorder=null,stream=null,timer=null,started=0,elapsedBase=0,syncing=false,stopping=false,syncPromise=null;
  const db=await new Promise((resolve,reject)=>{const r=indexedDB.open('followup_recordings_v2',1);r.onupgradeneeded=()=>r.result.createObjectStore('chunks',{keyPath:'key'});r.onsuccess=()=>resolve(r.result);r.onerror=()=>reject(r.error)});
  const storeOp=(write,fn)=>new Promise((resolve,reject)=>{const tx=db.transaction('chunks',write?'readwrite':'readonly'),store=tx.objectStore('chunks');let result;fn(store,value=>result=value);tx.oncomplete=()=>resolve(result);tx.onerror=()=>reject(tx.error)});
  const saveChunk=item=>storeOp(true,store=>store.put(item));
  const dropChunk=key=>storeOp(true,store=>store.delete(key));
  const localChunks=async id=>(await storeOp(false,(store,done)=>{const r=store.getAll();r.onsuccess=()=>done(r.result)})).filter(x=>x.recordId===id).sort((a,b)=>a.segment-b.segment||a.index-b.index);
  const saveMeta=()=>{if(meta)localStorage.setItem(pendingKey(meta.recordId),JSON.stringify(meta))};
  const oldMeta=id=>{try{return JSON.parse(localStorage.getItem(pendingKey(id))||'null')}catch{return null}};
  const format=n=>`${String(Math.floor(n/60)).padStart(2,'0')}:${String(n%60).padStart(2,'0')}`;
  const labels=people=>people.map(p=>p.patient_name+'（'+p.patient_code+'）').join('、');
  function resetSelection(ids=[]){
    chosen=new Set(ids);
    $('consentConfirmed').checked=false;
  }
  function togglePatient(id){
    if(active||creating||!tasks.find(t=>t.id===id)?.remaining_visits)return;
    if(chosen.has(id))chosen.delete(id);
    else if(chosen.size<3)chosen.add(id);
    else return;
    $('consentConfirmed').checked=false;
    render();
  }
  const stage=name=>{['selection','recordPage','review','done'].forEach(id=>$(id).classList.toggle('hidden',id!==name));const n=name==='selection'?1:name==='recordPage'?2:3;$('stageTag').textContent=`步骤 ${n} / 3`;[1,2,3].forEach(i=>$('s'+i).classList.toggle('on',i<=n))};
  let visitFilter='';
  function render(){
    const group=mode==='group';
    $('patientMode').classList.toggle('active',!group);$('groupMode').classList.toggle('active',group);
    $('patientPicker').classList.toggle('hidden',group);$('groupPicker').classList.toggle('hidden',!group);
    $('workbenchTitle').textContent='康音留痕 · 医护工作台';
    $('workbenchSubtitle').textContent=group?'选择服务站、医生和活动序号，全程录音':'选择服务站、医生和患者，完成录音随访';
    $('selectionTitle').textContent=group?'开始团体活动':'开始患者随访';
    $('selectionSubtitle').textContent=group?'请选择卫生服务中心、服务站、医生及第几次活动。':'请先选择卫生服务中心、服务站、医生及本次患者。';
    $('doctorHint').textContent=group?'同一活动序号可录多场。':'选择服务站和医生后显示该医生的随访任务。';
    $('consentText').textContent=group?'已向在场人员告知并取得录音同意':'已确认所有患者身份并取得录音授权';
    const q=$('patientSearch').value.trim().toLowerCase();
    const byId=new Map(tasks.map(t=>[t.id,t]));
    const people=active?.patients||Array.from(chosen,id=>byId.get(id)).filter(Boolean);
    const locked=!!active||creating;
    const events=new Map(tasks.map(t=>[t.event_id,t.event_name]));
    const picker=$('visitEvent'), previous=picker.value;
    picker.innerHTML='<option value="">全部活动</option>'+Array.from(events,([id,name])=>`<option value="${api.esc(id)}">${api.esc(name)}</option>`).join('');
    picker.value=events.has(previous)?previous:'';
    picker.classList.toggle('hidden',events.size<2);
    picker.disabled=locked;
    const event=picker.value||byId.get(chosen.values().next().value)?.event_id;
    for(const b of $('visitTabs').querySelectorAll('button'))b.setAttribute('aria-pressed',String(b.dataset.state===visitFilter));
    const distinct=new Map();
    for(const t of tasks){
      if(event&&t.event_id!==event)continue;
      if(!distinct.has(t.patient_id)||chosen.has(t.id))distinct.set(t.patient_id,t);
    }
    const visible=[...distinct.values()].filter(t=>(!visitFilter||t.progress_status===visitFilter)&&
      (t.patient_name+t.patient_code).toLowerCase().includes(q));
    visible.sort((a,b)=>Number(!a.remaining_visits)-Number(!b.remaining_visits));
    $('patientList').innerHTML=visible.map(t=>{
      const checked=chosen.has(t.id), done=!t.remaining_visits;
      const segments=Array.from({length:t.required_visits},(_,i)=>`<i class="${i<t.completed_visits?'filled':''}"></i>`).join('');
      return `<button type="button" class="patient ${t.progress_status} ${checked?'active':''}" role="checkbox" aria-checked="${checked}" ${locked||done||(!checked&&chosen.size>=3)?'disabled':''} data-id="${api.esc(t.id)}">
        <span class="avatar" aria-hidden="true">${done?'✓':checked?'☑':'☐'}</span>
        <span class="person"><span><b>${api.esc(t.patient_name)}</b><b class="vcount">${t.completed_visits} / ${t.required_visits} 次</b></span>
        <span class="pmeta">${api.esc(t.patient_code)}${events.size>1?' · '+api.esc(t.event_name):''}</span>
        <span><span class="segments" aria-hidden="true">${segments}</span><span class="vleft">${done?'已达标':t.completed_visits?'剩余 '+t.remaining_visits+' 次':'未开始'}</span></span></span></button>`;
    }).join('')||'<p class="tiny">没有符合条件的患者</p>';
    $('chosen').innerHTML=people.length?`<strong>已选择 ${people.length} / 3 名患者</strong> ${locked?'':'<button type="button" data-clear>清空</button>'}<br>`+
      people.map(p=>`<button type="button" data-id="${api.esc(p.task_id||p.id)}" ${locked?'disabled':''}>${api.esc(labels([p]))}${!locked?' · 第 '+(p.completed_visits+1)+' 次':''}${locked?'':' ×'}</button>`).join(''):'请选择患者';
    $('pickAudio').disabled=$('begin').disabled=!doctor||locked||(group?!$('groupRound').value:!chosen.size);
    for(const id of ['center','clinic','doctor','patientMode','groupMode','groupRound','consentConfirmed'])$(id).disabled=creating;
  }
  let doctorRequest=0;
  async function selectDoctor(){
    const request=++doctorRequest;
    doctor=directory.doctors.find(d=>d.id===$('doctor').value)||null;
    resetSelection();tasks=[];active=null;api.setToken('');
    $('patientSearch').value='';visitFilter='';$('visitEvent').value='';
    $('activity').textContent=doctor?'正在加载随访任务…':'请选择服务站和医生';
    render();
    if(doctor){
      const result=await api.request('/staff/select/'+encodeURIComponent(doctor.id),{method:'POST'});
      if(request!==doctorRequest)return;
      api.setToken(result.access_token);
      const [available,draft]=await Promise.all([api.request('/tasks'),api.request('/recordings/draft')]);
      if(request!==doctorRequest)return;
      tasks=available;
      localStorage.setItem('followup_doctor',doctor.id);
      if(draft)showResume(draft);
    }
    $('activity').textContent=doctor?`当前医生：${doctor.name}`:'请选择服务站和医生';render();
  }
  const centerOf=community=>community.name.includes('·')?community.name.split('·',1)[0]:'其他社区';
  const centerNames=[...new Set(directory.communities.map(centerOf))];
  async function selectCenter(restore=false){
    const sites=directory.communities.filter(c=>centerOf(c)===$('center').value);
    $('clinic').innerHTML='<option value="">请选择所属服务站</option>'+sites.map(c=>`<option value="${api.esc(c.id)}">${api.esc(c.name.includes('·')?c.name.slice(c.name.indexOf('·')+1):c.name)}</option>`).join('');
    const saved=restore?localStorage.getItem('followup_clinic'):null;
    $('clinic').value=sites.some(c=>c.id===saved)?saved:'';
    await selectClinic();
  }
  async function selectClinic(){localStorage.setItem('followup_clinic',$('clinic').value);const doctors=directory.doctors.filter(d=>d.community_id===$('clinic').value);$('doctor').innerHTML='<option value="">请选择医生</option>'+doctors.map(d=>`<option value="${api.esc(d.id)}">${api.esc(d.name)}</option>`).join('');const saved=localStorage.getItem('followup_doctor');$('doctor').value=doctors.some(d=>d.id===saved)?saved:'';await selectDoctor()}
  function showResume(draft){active=draft;mode=draft.kind;resetSelection(draft.task_ids);const same=draft.device_id===deviceId,imported=oldMeta(draft.id)?.fileCount;$('resumeContinue').textContent=imported?'继续上传':'继续录音';$('resumeDescription').textContent=`${draft.kind==='group'?'第 '+draft.group_round+' 次团体活动':'患者随访 · '+labels(draft.patients)}，创建于 ${new Date(draft.created_at).toLocaleString('zh-CN')}。`+(same?(imported?'可继续同步音频并归档。':'已上传片段保存在服务器，可继续录音。'):'此草稿在另一设备创建，请回原设备处理。');$('resumeContinue').disabled=!same;$('resumeAbandon').disabled=!same;$('resumeOverlay').classList.add('show');render()}
  async function hash(blob){const bytes=await crypto.subtle.digest('SHA-256',await blob.arrayBuffer());return [...new Uint8Array(bytes)].map(v=>v.toString(16).padStart(2,'0')).join('')}
  async function syncAll(){
    if(!active)return;if(!navigator.onLine){$('reviewSync').textContent='当前离线，联网后可继续上传';return false}
    if(syncPromise){const succeeded=await syncPromise;return succeeded&&(await localChunks(active.id)).length?syncAll():succeeded}
    syncPromise=(async()=>{
      try{let pending;while((pending=await localChunks(active.id)).length){for(const item of pending){await api.request(`/recordings/${active.id}/segments/${item.segment}/${item.index}`,{method:'PUT',headers:{'X-Content-SHA256':item.hash||await hash(item.blob),'X-Device-ID':deviceId,'X-Audio-Mime':item.mime},body:item.blob});await dropChunk(item.key);if(meta?.fileCount)$('reviewSync').textContent='已上传 '+(item.index+1)+' / '+meta.fileCount+' 个片段'}}const status=await api.request('/recordings/'+active.id);$('syncState').textContent=`已同步 ${status.chunks.length} 个片段到服务器`;$('reviewSync').textContent=$('syncState').textContent;return true}
      catch(error){$('syncState').textContent='网络异常，片段保存在本机：'+error.message;$('reviewSync').textContent=$('syncState').textContent;return false}
      finally{syncPromise=null}
    })();
    return syncPromise;
  }
  function identity(){const site=directory.communities.find(c=>c.id===$('clinic').value)?.name||'所属服务站';return mode==='group'?`${site} ｜ ${doctor?.name} ｜ 第 ${active?.group_round||$('groupRound').value} 次团体活动`:`${site} ｜ ${doctor?.name} ｜ ${labels(active.patients)}`}
  async function startMic(){
    if(!window.isSecureContext||!navigator.mediaDevices?.getUserMedia||!window.MediaRecorder)throw Error('请使用 HTTPS 或 localhost，并允许麦克风');
    stream=await navigator.mediaDevices.getUserMedia({audio:true});
    const mime=['audio/webm;codecs=opus','audio/mp4','audio/ogg;codecs=opus'].find(v=>MediaRecorder.isTypeSupported(v));
    recorder=new MediaRecorder(stream,mime?{mimeType:mime}:undefined);
    const segment=meta.nextSegment++;let index=0;const writes=[];saveMeta();
    recorder.ondataavailable=event=>{if(!event.data.size)return;const number=index++;writes.push((async()=>{const item={key:`${active.id}:${segment}:${number}`,recordId:active.id,segment,index:number,mime:recorder.mimeType,blob:event.data,hash:await hash(event.data)};await saveChunk(item);await syncAll()})())};
    recorder.onstop=async()=>{try{await Promise.all(writes);await syncAll()}catch(error){$('syncState').textContent=error.message}stream?.getTracks().forEach(track=>track.stop());stream=null;if(stopping){stopping=false;stage('review');$('reviewIdentity').textContent=identity();$('reviewTime').textContent=`累计录音：${format(meta.duration)}`}};
    recorder.start(5000);started=Date.now();elapsedBase=meta.duration;
    timer=setInterval(()=>{const seconds=elapsedBase+(recorder?.state==='recording'?Math.floor((Date.now()-started)/1000):0);$('clock').textContent=format(seconds);if(meta&&seconds>meta.duration){meta.duration=seconds;saveMeta()}if(seconds>=7200&&recorder?.state!=='inactive')$('finish').click()},1000);
    $('recordIdentity').textContent=identity();$('recState').textContent='● 正在录音';$('orb').classList.add('recording');stage('recordPage');
  }
  let previewURL=null;
  function clearPreview(){
    const audio=$('filePreview');
    audio.pause();audio.removeAttribute('src');audio.load();audio.classList.add('hidden');
    if(previewURL)URL.revokeObjectURL(previewURL);
    previewURL=null;
    $('redo').textContent='继续录音';
  }
  function reviewFile(file){
    clearPreview();
    stage('review');
    $('reviewIdentity').textContent=identity();
    $('reviewTime').textContent='已选音频 · '+meta.fileName+' · '+(meta.fileSize/1048576).toFixed(1)+' MB';
    $('notes').value=meta.note||'';
    $('redo').textContent='放弃本次上传';
    $('reviewSync').textContent='正在同步音频…';
    if(file){
      const audio=$('filePreview');
      previewURL=URL.createObjectURL(file);
      audio.src=previewURL;audio.classList.remove('hidden');
    }
    syncAll();
  }
  const audioTypes={mp3:'mpeg',m4a:'mp4',mp4:'mp4',wav:'wav',aac:'aac',ogg:'ogg',opus:'ogg',webm:'webm',flac:'flac',amr:'amr','3gp':'3gpp'};
  async function importFile(file,mime){
    const size=4*1024*1024,id=active.id;
    meta.fileCount=Math.ceil(file.size/size);
    meta.fileName=file.name;meta.fileSize=file.size;meta.nextSegment=1;saveMeta();
    // A transaction stores all slices or none. Never finalize an interrupted prefix.
    await storeOp(true,store=>{
      for(let index=0;index<meta.fileCount;index++){
        const blob=file.slice(index*size,(index+1)*size,mime);
        store.put({key:id+':0:'+index,recordId:id,segment:0,index,mime,blob});
      }
    });
    reviewFile(file);
  }
  async function create(file=null){
    let mime;
    if(file){
      const ext=file.name.split('.').pop().toLowerCase();
      if(!Object.hasOwn(audioTypes,ext)||file.type.startsWith('video/')&&ext!=='webm')return alert('请选择 MP3、M4A、WAV 等音频文件。');
      if(!file.size||file.size>512*1024*1024)return alert('文件不能为空或超过 512 MB。');
      mime='audio/'+audioTypes[ext];
    }
    if(!$('consentConfirmed').checked)return alert('请先确认已取得录音授权。');
    if(creating||active)return;creating=true;render();
    try{active=await api.request('/recordings/draft',{method:'POST',body:JSON.stringify({kind:mode,task_ids:mode==='patient'?[...chosen]:null,group_round:mode==='group'?Number($('groupRound').value):null,consent_confirmed:true,device_id:deviceId})});meta={recordId:active.id,mode,duration:0,nextSegment:0,wantFinish:false,note:''};saveMeta();if(file)await importFile(file,mime);else await startMic();render()}
    catch(error){alert((file?'无法导入音频，请检查文件和设备剩余空间：':'无法开始录音：')+error.message);if(active)showResume(active)}
    finally{creating=false;render();if(!active)refreshProgress()}
  }
  async function submit(){
    if(!active||!meta||$('submit').disabled)return;$('redo').disabled=true;meta.wantFinish=true;meta.note=$('notes').value.trim();saveMeta();$('submit').disabled=true;$('submit').textContent='正在同步并归档…';
    try{await syncAll();if((await localChunks(active.id)).length)throw Error('还有片段仅在本机，请联网后重试');const status=await api.request('/recordings/'+active.id),expected=meta.fileCount?{0:meta.fileCount}:{};if(!meta.fileCount)for(const c of status.chunks)expected[c.segment]=Math.max(expected[c.segment]||0,c.index+1);await api.request(`/recordings/${active.id}/finish`,{method:'POST',headers:{'X-Device-ID':deviceId},body:JSON.stringify({expected,duration_seconds:Math.max(1,meta.duration),note:meta.note})});const id=active.id;localStorage.removeItem(pendingKey(id));clearPreview();meta=null;active=null;$('doneDetails').textContent=`记录编号 ${id} · 已上传并等待转录`;resetSelection();stage('done');render();
      if(mode==='patient'){
        const request=doctorRequest;
        tasks=[];render();
        try{
          const available=await api.request('/tasks');
          if(request===doctorRequest){tasks=available;render()}
        }catch{alert('录音已归档，任务列表更新失败，请重新选择医生。')}
      }}
    catch(error){$('reviewSync').textContent=(error.status===422?'无法归档：':'待同步：')+error.message}
    finally{$('redo').disabled=false;$('submit').disabled=false;$('submit').textContent='结束并归档'}
  }
  async function abandon(){if(!active||!confirm('确定放弃这条录音？已保存的片段也会删除。'))return;await api.request(`/recordings/${active.id}/abandon`,{method:'POST',headers:{'X-Device-ID':deviceId}});if(recorder&&recorder.state!=='inactive'){recorder.onstop=null;recorder.ondataavailable=null;recorder.stop()}stream?.getTracks().forEach(t=>t.stop());clearInterval(timer);for(const item of await localChunks(active.id))await dropChunk(item.key);localStorage.removeItem(pendingKey(active.id));clearPreview();$('notes').value='';active=null;resetSelection();meta=null;recorder=null;$('resumeOverlay').classList.remove('show');stage('selection');render()}
  $('center').innerHTML='<option value="">请选择卫生服务中心</option>'+centerNames.map(name=>`<option value="${api.esc(name)}">${api.esc(name==='演示'?'演示社区':name)}</option>`).join('');
  const savedSite=directory.communities.find(c=>c.id===localStorage.getItem('followup_clinic'));
  $('center').value=savedSite?centerOf(savedSite):'';
  $('center').onchange=()=>selectCenter().catch(e=>alert(e.message));$('clinic').onchange=()=>selectClinic().catch(e=>alert(e.message));$('doctor').onchange=()=>selectDoctor().catch(e=>alert(e.message));
  $('patientMode').onclick=()=>{if(active)return showResume(active);mode='patient';$('consentConfirmed').checked=false;render()};$('groupMode').onclick=()=>{if(active)return showResume(active);mode='group';$('consentConfirmed').checked=false;render()};
  $('visitEvent').onchange=()=>{resetSelection();render()};
  $('visitTabs').onclick=e=>{const b=e.target.closest('[data-state]');if(b){visitFilter=b.dataset.state;render()}};
  let refreshing=false;
  async function refreshProgress(){
    if(refreshing||!doctor||mode!=='patient'||creating||active||document.hidden)return;
    const request=doctorRequest;
    refreshing=true;
    try{
      const available=await api.request('/tasks');
      if(request!==doctorRequest||creating||active)return;
      const old=new Map(tasks.map(t=>[t.id,t.completed_visits]));
      const valid=available.filter(t=>chosen.has(t.id)&&t.remaining_visits);
      if(valid.length!==chosen.size||valid.some(t=>old.get(t.id)!==t.completed_visits)){
        resetSelection(valid.map(t=>t.id));
        $('activity').textContent='随访进度已更新，请重新核对名单并确认授权';
      }
      if(JSON.stringify(available)!==JSON.stringify(tasks)){tasks=available;render()}
    }catch{/* Keep the last known roster while offline. Creation is validated on the server. */}
    finally{refreshing=false}
  }
  setInterval(refreshProgress,30000);
  window.addEventListener('focus',refreshProgress);
  $('groupRound').onchange=render;$('patientSearch').oninput=render;$('patientList').onclick=e=>{const b=e.target.closest('[data-id]');if(b)togglePatient(b.dataset.id)};$('begin').onclick=()=>create();
  $('pickAudio').onclick=()=>{
    if(!$('consentConfirmed').checked)return alert('请先确认已取得录音授权。');
    $('audioFile').value='';$('audioFile').click();
  };
  $('audioFile').onchange=()=>{
    const file=$('audioFile').files[0];
    $('audioFile').value='';
    if(file&&!$('pickAudio').disabled)create(file);
  };
  $('chosen').onclick=e=>{
    if(active||creating)return;
    if(e.target.closest('[data-clear]')){resetSelection();render();return}
    const b=e.target.closest('[data-id]');if(b)togglePatient(b.dataset.id);
  };
  $('pause').onclick=()=>{if(!recorder)return;if(recorder.state==='recording'){elapsedBase+=Math.floor((Date.now()-started)/1000);recorder.pause();$('pause').textContent='▶ 继续';$('recState').textContent='已暂停';$('orb').classList.remove('recording')}else if(recorder.state==='paused'){recorder.resume();started=Date.now();$('pause').textContent='Ⅱ 暂停';$('recState').textContent='● 正在录音';$('orb').classList.add('recording')}};
  $('finish').onclick=()=>{if(!recorder||recorder.state==='inactive')return;meta.duration=elapsedBase+(recorder.state==='recording'?Math.floor((Date.now()-started)/1000):0);saveMeta();stopping=true;clearInterval(timer);recorder.stop()};
  $('cancel').onclick=()=>abandon().catch(e=>alert(e.message));$('submit').onclick=submit;$('redo').onclick=()=>{if(meta.fileCount)return abandon().catch(e=>alert(e.message));meta.wantFinish=false;saveMeta();startMic().catch(e=>alert(e.message))};
  $('home').onclick=()=>{resetSelection();$('consentConfirmed').checked=false;$('notes').value='';stage('selection');render()};
  $('resumeContinue').onclick=async()=>{$('resumeOverlay').classList.remove('show');meta=oldMeta(active.id);if(!meta||meta.recordId!==active.id)meta={recordId:active.id,mode:active.kind,duration:0,nextSegment:0,wantFinish:false,note:''};if(meta.fileCount){reviewFile();if(meta.wantFinish)await submit();return}const cached=await localChunks(active.id);meta.nextSegment=Math.max(meta.nextSegment,...active.chunks.map(c=>c.segment+1),...cached.map(c=>c.segment+1),0);saveMeta();if(meta.wantFinish){$('notes').value=meta.note||'';stage('review');$('reviewIdentity').textContent=identity();$('reviewTime').textContent='累计录音：'+format(meta.duration);await submit()}else await startMic().catch(e=>alert(e.message))};
  $('resumeLater').onclick=()=>{$('resumeOverlay').classList.remove('show');stage('selection');render()};$('resumeAbandon').onclick=()=>abandon().catch(e=>alert(e.message));
  window.addEventListener('online',()=>syncAll().then(()=>{if(meta?.wantFinish)submit()}));
  document.addEventListener('visibilitychange',()=>{if(document.hidden&&recorder?.state==='recording')recorder.requestData()});
  if(!window.isSecureContext&&location.hostname!=='localhost'){$('secureNotice').textContent='录音需要 HTTPS 或本机 localhost';$('secureNotice').classList.remove('hidden')}
  await selectCenter(true);render();stage('selection');
})().catch(error=>{document.getElementById('activity').textContent='加载失败：'+error.message});
