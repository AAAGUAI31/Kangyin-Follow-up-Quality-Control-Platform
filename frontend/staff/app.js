(async () => {
  'use strict';
  const api = FollowupAPI, $ = id => document.getElementById(id);
  const user = await api.login('staff');
  const [events, communities] = await Promise.all([api.request('/events'), api.request('/communities')]);
  let tasks = await api.request('/tasks');
  let chosen = null, recorder = null, stream = null, chunks = [], audioBlob = null, audioUrl = null, recordId = null, elapsed = 0, accumulated = 0, startMs = 0, interval = null, starting = false;
  const pendingKey='followup_pending_v1';
  function cacheOpen(){return new Promise((resolve,reject)=>{const r=indexedDB.open('followup_upload_cache',1);r.onupgradeneeded=()=>{r.result.createObjectStore('audio');r.result.createObjectStore('chunks')};r.onsuccess=()=>resolve(r.result);r.onerror=()=>reject(r.error)})}
  async function cachePut(store,key,value){const db=await cacheOpen();return new Promise((resolve,reject)=>{const tx=db.transaction(store,'readwrite');tx.objectStore(store).put(value,key);tx.oncomplete=()=>{db.close();resolve()};tx.onerror=()=>{db.close();reject(tx.error)}})}
  async function cacheGet(store,key){const db=await cacheOpen();return new Promise((resolve,reject)=>{const tx=db.transaction(store);const r=tx.objectStore(store).get(key);r.onsuccess=()=>{db.close();resolve(r.result)};r.onerror=()=>{db.close();reject(r.error)}})}
  async function cacheChunks(id){const db=await cacheOpen();return new Promise((resolve,reject)=>{const tx=db.transaction('chunks');const r=tx.objectStore('chunks').getAll(IDBKeyRange.bound(id+':',id+':\uffff'));r.onsuccess=()=>{db.close();resolve(r.result)};r.onerror=()=>{db.close();reject(r.error)}})}
  async function cacheClear(id){const db=await cacheOpen();return new Promise((resolve,reject)=>{const tx=db.transaction(['audio','chunks'],'readwrite');tx.objectStore('audio').delete(id);const r=tx.objectStore('chunks').openCursor(IDBKeyRange.bound(id+':',id+':\uffff'));r.onsuccess=()=>{const c=r.result;if(c){c.delete();c.continue()}};tx.oncomplete=()=>{db.close();resolve()};tx.onerror=()=>{db.close();reject(tx.error)}})}
  const name = user.display_name;
  $('clinic').innerHTML = communities.map(c => `<option value="${api.esc(c.id)}">${api.esc(c.name)}</option>`).join('');
  $('clinic').value = user.community_id || communities[0]?.id || '';
  $('clinic').disabled = true;
  $('doctor').innerHTML = `<option value="${api.esc(user.id)}">${api.esc(name)}</option>`;
  $('doctor').disabled = true;
  $('todayCompleted').textContent = tasks.filter(t => t.status === 'completed').length;
  $('taskTotal').textContent = tasks.length;
  $('systemStatus').textContent = '已连接服务器';
  $('activity').textContent = `当前活动：${events[0]?.name || '无'}`;
  function format(s) { return `${String(Math.floor(s/60)).padStart(2,'0')}:${String(s%60).padStart(2,'0')}`; }
  function task() { return tasks.find(t => t.id === chosen); }
  function render() {
    const q = $('patientSearch').value.trim().toLowerCase();
    const list = tasks.filter(t => (t.patient_name + t.patient_code).toLowerCase().includes(q));
    $('patientList').innerHTML = list.length ? list.map(t => `<button class="patient ${chosen===t.id?'active':''}" data-id="${api.esc(t.id)}"><span class="avatar">${api.esc(t.patient_name[0])}</span><span><span class="pname">${api.esc(t.patient_name)}</span><br><span class="pmeta">${api.esc(t.sex)} · ${api.esc(t.age)}岁 · ${api.esc(t.patient_code)} · ${t.status==='completed'?'已完成':'待完成'}</span></span><span class="check">${chosen===t.id?'✓':'○'}</span></button>`).join('') : '<div class="tiny">没有找到任务</div>';
    $('chosen').textContent = task() ? `${task().patient_name} · ${task().patient_code} · ${task().event_name}` : '请选择患者后查看随访信息';
    $('begin').disabled = !task();
  }
  function stage(page) {
    ['selection','recordPage','review','done'].forEach(id => $(id).classList.toggle('hidden',id!==page));
    const n=page==='selection'?1:page==='recordPage'?2:3;
    $('stageTag').textContent=`步骤 ${n} / 3`;
    [1,2,3].forEach(i=>$('s'+i).classList.toggle('on',i<=n));
  }
  function cleanup() {
    clearInterval(interval); if (stream) stream.getTracks().forEach(t=>t.stop()); stream=null;
    if (audioUrl) URL.revokeObjectURL(audioUrl); audioUrl=null; recorder=null; chunks=[]; audioBlob=null;
    elapsed=0; accumulated=0; startMs=0; recordId=null; $('clock').textContent='00:00'; $('orb').classList.remove('recording');
  }
  function tick() { elapsed=accumulated+(recorder?.state==='recording'?Math.floor((Date.now()-startMs)/1000):0); $('clock').textContent=format(elapsed); }
  async function beginRecording() {
    if (starting || !task()) return;
    if (!$('consentConfirmed').checked) { alert('请先确认已取得患者录音授权。'); return; }
    if (!navigator.mediaDevices?.getUserMedia || !window.MediaRecorder) { alert('请在 HTTPS 或 localhost 中使用支持录音的浏览器。'); return; }
    starting=true; $('begin').disabled=true;
    try {
      stream=await navigator.mediaDevices.getUserMedia({audio:true});
      const created=await api.request('/followups',{method:'POST',headers:{'Idempotency-Key':crypto.randomUUID()},body:JSON.stringify({task_id:chosen,consent_confirmed:true})});
      recordId=created.id;
      localStorage.setItem(pendingKey,JSON.stringify({recordId,taskId:chosen,mime:'audio/webm',duration:0}));
      recorder=new MediaRecorder(stream); chunks=[];
      let chunkIndex=0;
      recorder.ondataavailable=e=>{if(e.data.size){chunks.push(e.data);cachePut('chunks',recordId+':'+String(chunkIndex++).padStart(8,'0'),e.data).catch(()=>{})}};
      recorder.onstop=()=>{
        audioBlob=new Blob(chunks,{type:recorder.mimeType||'audio/webm'});
        cachePut('audio',recordId,audioBlob).catch(()=>{});
        localStorage.setItem(pendingKey,JSON.stringify({recordId,taskId:chosen,mime:audioBlob.type,duration:elapsed}));
        audioUrl=URL.createObjectURL(audioBlob); $('preview').src=audioUrl;
        $('reviewIdentity').textContent=$('recordIdentity').textContent;
        $('reviewTime').textContent=`随访时长：${format(elapsed)} · 录音格式：${audioBlob.type}`;
        if(stream) stream.getTracks().forEach(t=>t.stop()); stream=null; stage('review');
      };
      recorder.start(5000); startMs=Date.now(); accumulated=0; elapsed=0;
      interval=setInterval(tick,250); $('orb').classList.add('recording'); $('recState').textContent='● 正在录音'; stage('recordPage');
      $('activity').textContent='录音记录：'+recordId;
    } catch(e) { if(stream)stream.getTracks().forEach(t=>t.stop()); stream=null; alert('无法开始随访：'+e.message); }
    finally { starting=false; $('begin').disabled=false; }
  }
  $('patientSearch').oninput=render;
  $('patientList').onclick=e=>{const b=e.target.closest('[data-id]');if(b){chosen=b.dataset.id;render()}};
  $('begin').onclick=()=>{if(!task())return; $('recordIdentity').textContent=`${task().community_name} ｜ ${name} ｜ ${task().patient_name}（${task().patient_code}）`; beginRecording()};
  $('pause').onclick=()=>{if(!recorder)return;if(recorder.state==='recording'){recorder.pause();accumulated+=Math.floor((Date.now()-startMs)/1000);$('pause').textContent='▶ 继续';$('recState').textContent='已暂停录音';$('orb').classList.remove('recording')}else if(recorder.state==='paused'){recorder.resume();startMs=Date.now();$('pause').textContent='Ⅱ 暂停';$('recState').textContent='● 正在录音';$('orb').classList.add('recording')}tick()};
  $('finish').onclick=()=>{if(!recorder||recorder.state==='inactive')return;if(recorder.state==='recording')accumulated+=Math.floor((Date.now()-startMs)/1000);elapsed=accumulated;clearInterval(interval);recorder.stop();$('pause').textContent='Ⅱ 暂停'};
  $('cancel').onclick=()=>{if(!confirm('取消本次随访？未提交录音将被丢弃。'))return;if(recorder&&recorder.state!=='inactive'){recorder.onstop=null;recorder.stop()}const id=recordId;cleanup();localStorage.removeItem(pendingKey);if(id)cacheClear(id).catch(()=>{});stage('selection')};
  $('redo').onclick=async()=>{if(!confirm('丢弃本次录音并重新录制？'))return;const id=recordId;cleanup();localStorage.removeItem(pendingKey);if(id)cacheClear(id).catch(()=>{});await beginRecording()};
  $('submit').onclick=async()=>{
    if(!audioBlob||!recordId)return;
    $('submit').disabled=true; $('submit').textContent='正在上传…';
    try {
      const digest=await crypto.subtle.digest('SHA-256',await audioBlob.arrayBuffer());
      const hash=Array.from(new Uint8Array(digest),x=>x.toString(16).padStart(2,'0')).join('');
      const form=new FormData(); form.append('file',audioBlob,recordId+'.webm');
      await api.request(`/followups/${recordId}/audio`,{method:'POST',headers:{'X-Content-SHA256':hash},body:form});
      await api.request(`/followups/${recordId}/finalize`,{method:'POST',body:JSON.stringify({duration_seconds:elapsed,note:$('notes').value.trim()})});
      localStorage.removeItem(pendingKey); cacheClear(recordId).catch(()=>{});
      $('doneDetails').textContent=`记录编号 ${recordId} · ${format(elapsed)} · 音频已上传`;
      $('activity').textContent='归档成功：'+recordId;
      tasks=await api.request('/tasks'); $('todayCompleted').textContent=tasks.filter(t=>t.status==='completed').length; stage('done');
    } catch(e) { alert('提交失败，可再次点击提交重试：'+e.message); }
    finally { $('submit').disabled=false; $('submit').textContent='提交随访记录'; }
  };
  $('home').onclick=()=>{cleanup();chosen=null;$('patientSearch').value='';$('notes').value='';$('consentConfirmed').checked=false;$('preview').removeAttribute('src');render();stage('selection')};
  render(); stage('selection');
  try{
    const pending=JSON.parse(localStorage.getItem(pendingKey)||'null');
    if(pending?.recordId && tasks.some(t=>t.id===pending.taskId)){
      const saved=await cacheGet('audio',pending.recordId);
      const parts=saved?null:await cacheChunks(pending.recordId);
      const recovered=saved||(parts?.length?new Blob(parts,{type:pending.mime||'audio/webm'}):null);
      if(recovered && confirm('发现上次未提交的随访录音，是否恢复并继续上传？')){
        recordId=pending.recordId;chosen=pending.taskId;audioBlob=recovered;elapsed=pending.duration||0;
        audioUrl=URL.createObjectURL(audioBlob);$('preview').src=audioUrl;
        $('reviewIdentity').textContent=`${task().community_name} ｜ ${name} ｜ ${task().patient_name}（${task().patient_code}）`;
        $('reviewTime').textContent=`随访时长：${format(elapsed)} · 恢复的录音`;
        render();stage('review');
      }
    }
  }catch(e){console.warn('录音缓存恢复失败',e)}
})();
