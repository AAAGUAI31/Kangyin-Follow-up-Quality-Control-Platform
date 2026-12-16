(async () => {
  'use strict';
  const api = FollowupAPI, $ = id => document.getElementById(id);
  if (!window.isSecureContext && location.hostname !== 'localhost') {
    const httpsUrl = `https://${location.hostname}:8443/staff/`;
    $('secureNotice').innerHTML = `录音需要安全连接。先在手机或电脑上安装并信任<a href="http://${location.hostname}:8081/local-ca.crt">本地测试证书</a>，然后<a href="${httpsUrl}">打开 HTTPS 医护端</a>。`;
    $('secureNotice').classList.remove('hidden');
  }
  api.useRole('staff');
  const directory = await api.request('/staff/directory');
  let events = [], tasks = [], name = '';
  let chosen = null, recorder = null, stream = null, chunks = [], audioBlob = null, audioUrl = null, recordId = null, elapsed = 0, accumulated = 0, startMs = 0, interval = null, starting = false, sharedConflict = false;
  const pendingKey='followup_pending_v1';
  function cacheOpen(){return new Promise((resolve,reject)=>{const r=indexedDB.open('followup_upload_cache',1);r.onupgradeneeded=()=>{r.result.createObjectStore('audio');r.result.createObjectStore('chunks')};r.onsuccess=()=>resolve(r.result);r.onerror=()=>reject(r.error)})}
  async function cachePut(store,key,value){const db=await cacheOpen();return new Promise((resolve,reject)=>{const tx=db.transaction(store,'readwrite');tx.objectStore(store).put(value,key);tx.oncomplete=()=>{db.close();resolve()};tx.onerror=()=>{db.close();reject(tx.error)}})}
  async function cacheGet(store,key){const db=await cacheOpen();return new Promise((resolve,reject)=>{const tx=db.transaction(store);const r=tx.objectStore(store).get(key);r.onsuccess=()=>{db.close();resolve(r.result)};r.onerror=()=>{db.close();reject(r.error)}})}
  async function cacheChunks(id){const db=await cacheOpen();return new Promise((resolve,reject)=>{const tx=db.transaction('chunks');const r=tx.objectStore('chunks').getAll(IDBKeyRange.bound(id+':',id+':\uffff'));r.onsuccess=()=>{db.close();resolve(r.result)};r.onerror=()=>{db.close();reject(r.error)}})}
  async function cacheClear(id){const db=await cacheOpen();return new Promise((resolve,reject)=>{const tx=db.transaction(['audio','chunks'],'readwrite');tx.objectStore('audio').delete(id);const r=tx.objectStore('chunks').openCursor(IDBKeyRange.bound(id+':',id+':\uffff'));r.onsuccess=()=>{const c=r.result;if(c){c.delete();c.continue()}};tx.oncomplete=()=>{db.close();resolve()};tx.onerror=()=>{db.close();reject(tx.error)}})}
  $('clinic').innerHTML = '<option value="">请选择社区</option>' + directory.communities.map(c => `<option value="${api.esc(c.id)}">${api.esc(c.name)}</option>`).join('');
  $('clinic').value = localStorage.getItem('followup_clinic') || '';
  async function selectDoctor() {
    const doctor = directory.doctors.find(d => d.id === $('doctor').value);
    chosen = null; tasks = []; name = doctor?.name || ''; api.setToken('');
    if (doctor) {
      const result = await api.request('/staff/select/' + encodeURIComponent(doctor.id), {method:'POST'});
      api.setToken(result.access_token);
      [events, tasks] = await Promise.all([api.request('/events'), api.request('/tasks')]);
      localStorage.setItem('followup_doctor', doctor.id);
    }
    $('activity').textContent = doctor ? `当前医生：${name} · ${tasks.filter(t => t.status === 'completed').length}/${tasks.length} 项已完成` : '请选择社区和随访医生';
    $('patientSearch').value = ''; render();
  }
  async function selectClinic() {
    const id = $('clinic').value;
    localStorage.setItem('followup_clinic', id);
    const doctors = directory.doctors.filter(d => d.community_id === id);
    $('doctor').innerHTML = '<option value="">请选择医生</option>' + doctors.map(d => `<option value="${api.esc(d.id)}">${api.esc(d.name)}</option>`).join('');
    const saved = localStorage.getItem('followup_doctor');
    $('doctor').value = doctors.some(d => d.id === saved) ? saved : '';
    await selectDoctor();
  }
  $('clinic').onchange = () => selectClinic().catch(e => { $('activity').textContent = '加载任务失败：' + e.message; });
  $('doctor').onchange = () => selectDoctor().catch(e => { $('activity').textContent = '加载任务失败：' + e.message; });
  await selectClinic();
  function format(s) { return `${String(Math.floor(s/60)).padStart(2,'0')}:${String(s%60).padStart(2,'0')}`; }
  function task() { return tasks.find(t => t.id === chosen); }
  function render() {
    const q = $('patientSearch').value.trim().toLowerCase();
    const list = tasks.filter(t => (t.patient_name + t.patient_code).toLowerCase().includes(q));
    $('patientList').innerHTML = list.length ? list.map(t => `<button class="patient ${chosen===t.id?'active':''}" data-id="${api.esc(t.id)}"><span class="avatar">${api.esc(t.patient_name[0])}</span><span><span class="pname">${api.esc(t.patient_name)}</span><br><span class="pmeta">${api.esc(t.sex)} · ${t.age == null ? '年龄未录入' : api.esc(t.age)+'岁'} · ${api.esc(t.patient_code)} · ${t.status==='completed'?'已完成':'待完成'}</span></span><span class="check">${chosen===t.id?'✓':'○'}</span></button>`).join('') : '<div class="tiny">没有找到任务</div>';
    $('chosen').textContent = task() ? `${task().patient_name} · ${task().patient_code} · ${task().event_name}` : '请选择患者后查看随访信息';
    $('begin').disabled = !task() || !name || (task().is_shared && task().status === 'completed');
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
    if (!navigator.mediaDevices?.getUserMedia || !window.MediaRecorder) { alert('录音需要 HTTPS 安全连接。请安装并信任本地测试证书，再打开 HTTPS 医护端。'); return; }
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
    } catch(e) { if(stream)stream.getTracks().forEach(t=>t.stop()); stream=null; if(e.status===409){try{tasks=await api.request('/tasks')}catch{}} render(); alert(e.name === 'NotAllowedError' ? '麦克风权限被拒绝。请在浏览器地址栏的网站权限中允许麦克风，再重试。' : '无法开始随访：'+e.message); }
    finally { starting=false; render(); }
  }
  $('patientSearch').oninput=render;
  $('patientList').onclick=e=>{const b=e.target.closest('[data-id]');if(b){chosen=b.dataset.id;render()}};
  $('begin').onclick=()=>{if(!task())return; $('recordIdentity').textContent=`${task().community_name} ｜ ${name} ｜ ${task().patient_name}（${task().patient_code}）`; beginRecording()};
  $('pause').onclick=()=>{if(!recorder)return;if(recorder.state==='recording'){recorder.pause();accumulated+=Math.floor((Date.now()-startMs)/1000);$('pause').textContent='▶ 继续';$('recState').textContent='已暂停录音';$('orb').classList.remove('recording')}else if(recorder.state==='paused'){recorder.resume();startMs=Date.now();$('pause').textContent='Ⅱ 暂停';$('recState').textContent='● 正在录音';$('orb').classList.add('recording')}tick()};
  $('finish').onclick=()=>{if(!recorder||recorder.state==='inactive')return;if(recorder.state==='recording')accumulated+=Math.floor((Date.now()-startMs)/1000);elapsed=accumulated;clearInterval(interval);recorder.stop();$('pause').textContent='Ⅱ 暂停'};
  $('cancel').onclick=()=>{if(!confirm('取消本次随访？未提交录音将被丢弃。'))return;if(recorder&&recorder.state!=='inactive'){recorder.onstop=null;recorder.stop()}const id=recordId;cleanup();localStorage.removeItem(pendingKey);if(id)cacheClear(id).catch(()=>{});stage('selection')};
  $('redo').onclick=async()=>{if(!confirm('丢弃本次录音并重新录制？'))return;const id=recordId;cleanup();localStorage.removeItem(pendingKey);if(id)cacheClear(id).catch(()=>{});await beginRecording()};
  $('submit').onclick=async()=>{
    if(!audioBlob||!recordId||sharedConflict)return;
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
      tasks=await api.request('/tasks'); stage('done');
    } catch(e) {
      if(e.status===409 && e.message.includes('已由其他医生完成')){
        sharedConflict=true;
        alert('该患者已由另一位医生完成本轮随访。当前录音未计入有效记录，录音仍保存在本机浏览器中，请联系管理员处理。');
        try{tasks=await api.request('/tasks')}catch{}
      } else alert('提交失败，可再次点击提交重试：'+e.message);
    }
    finally { $('submit').disabled=sharedConflict; $('submit').textContent=sharedConflict?'请联系管理员处理':'提交随访记录'; }
  };
  $('home').onclick=()=>{cleanup();sharedConflict=false;chosen=null;$('patientSearch').value='';$('notes').value='';$('consentConfirmed').checked=false;$('preview').removeAttribute('src');render();stage('selection')};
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
