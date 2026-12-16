(async () => {
  'use strict';
  const api=FollowupAPI,$=id=>document.getElementById(id);
  await api.login('admin');
  let [events,communities]=await Promise.all([api.request('/events'),api.request('/communities')]);
  const eventFilter=document.createElement('select'); eventFilter.id='eventFilter';
  document.querySelector('.filters').prepend(eventFilter);
  function renderEventOptions(selected=''){
    eventFilter.innerHTML='<option value="">全部活动</option>'+events.map(e=>`<option value="${api.esc(e.id)}">${api.esc(e.name)}</option>`).join('');
    $('importEvent').innerHTML='<option value="">选择活动</option>'+events.map(e=>`<option value="${api.esc(e.id)}">${api.esc(e.name)}</option>`).join('');
    if(selected){eventFilter.value=selected;$('importEvent').value=selected}
  }
  renderEventOptions();
  $('clinicFilter').innerHTML='<option value="">全部院区</option>'+communities.map(c=>`<option value="${api.esc(c.id)}">${api.esc(c.name)}</option>`).join('');
  $('staffCommunity').innerHTML='<option value="">选择社区</option>'+communities.map(c=>`<option value="${api.esc(c.id)}">${api.esc(c.name)}</option>`).join('');
  $('groupCommunity').innerHTML='<option value="">全部社区</option>'+communities.map(c=>`<option value="${api.esc(c.id)}">${api.esc(c.name)}</option>`).join('');
  document.querySelector('.sidefoot').textContent=`${communities.length} 个社区 · 管理员工作台`;
  let tasks=[],records=[],groupRows=[],page='overview',level=0,drillCommunity='',drillDoctor='',audioUrl=null;
  const fmt=s=>s?new Date(s).toLocaleString('zh-CN',{hour12:false}):'—';
  function matches(t) {
    const q=$('search').value.trim().toLowerCase();
    return (!eventFilter.value||t.event_id===eventFilter.value)&&(!$('clinicFilter').value||t.community_id===$('clinicFilter').value)&&(!$('doctorFilter').value||t.assigned_user_id===$('doctorFilter').value)&&(!$('statusFilter').value||t.status===$('statusFilter').value)&&(!q||(t.community_name+t.doctor_name+t.patient_name+t.patient_code).toLowerCase().includes(q));
  }
  function filtered(){return tasks.filter(matches)}
  function updateDoctors(){
    const old=$('doctorFilter').value;
    const unique=new Map(tasks.filter(t=>!$('clinicFilter').value||t.community_id===$('clinicFilter').value).map(t=>[t.assigned_user_id,t.doctor_name]));
    $('doctorFilter').innerHTML='<option value="">全部医生</option>'+[...unique].filter(([id])=>id).map(([id,name])=>`<option value="${api.esc(id)}">${api.esc(name)}</option>`).join('');
    $('doctorFilter').value=unique.has(old)?old:'';
  }
  async function load(){
    tasks=await api.request('/tasks');
    groupRows=await api.request('/recordings');
    records=[]; let p=1, total=1;
    while(records.length<total){const result=await api.request(`/followups?page=${p++}&page_size=100`); total=result.total; records.push(...result.items); if(!result.items.length)break;}
    updateDoctors(); render();
  }
  function render(){
    const rows=filtered(), completed=rows.filter(t=>t.status==='completed').length, rate=rows.length?Math.round(completed/rows.length*100):0;
    $('total').textContent=rows.length; $('completed').textContent=completed; $('pending').textContent=rows.length-completed; $('rate').textContent=rate+'%';
    $('donutValue').textContent=rate+'%'; $('doneLegend').textContent=completed; $('pendingLegend').textContent=rows.length-completed;
    $('donut').style.background=`conic-gradient(#119576 ${rate}%,#e4a747 ${rate}% 100%)`;
    const groups=communities.map(c=>({id:c.id,name:c.name,rows:rows.filter(t=>t.community_id===c.id)})).filter(g=>g.rows.length);
    $('chart').innerHTML=groups.slice(0,16).map(g=>{const p=Math.round(g.rows.filter(t=>t.status==='completed').length/g.rows.length*100);return `<div class="baritem"><span class="barval">${p}%</span><div class="bar" style="height:${Math.max(p,2)}%"></div><span class="barlabel">${api.esc(g.name.slice(0,3))}</span></div>`}).join('');
    renderHierarchy(rows,groups); renderRecords(rows); renderGroups();
  }
  function renderGroups(){
    const rows=groupRows.filter(r=>(!$('groupCommunity').value||r.community_id===$('groupCommunity').value)&&(!$('groupRoundFilter').value||String(r.group_round)===$('groupRoundFilter').value)&&(!$('groupStatus').value||r.draft_state===$('groupStatus').value));
    $('groupCount').textContent=rows.length+' 场活动';
    $('groupBody').innerHTML=rows.map(r=>`<tr><td>${api.esc(r.community_name)}</td><td>${api.esc(r.doctor_name)}</td><td>第 ${r.group_round} 次</td><td>${fmt(r.created_at)}</td><td>${r.draft_state==='finalized'?'已归档':r.draft_state==='abandoned'?'已放弃':'未完成'}</td><td>${api.esc(r.transcription_status)}</td><td><button class="linkbtn" data-group="${api.esc(r.id)}">查看</button></td></tr>`).join('')||'<tr><td colspan="7" class="empty">暂无团体活动记录</td></tr>';
  }
  async function groupDetails(id){
    const r=groupRows.find(item=>item.id===id), transcript=await api.request(`/recordings/${id}/transcript`);
    if(!r)return;
    const fields=[['记录编号',r.id],['社区',r.community_name],['医生',r.doctor_name],['活动','第 '+r.group_round+' 次'],['开始时间',fmt(r.created_at)],['完成时间',fmt(r.completed_at)],['时长',r.duration_seconds==null?'—':r.duration_seconds+' 秒'],['转录状态',r.transcription_status]];
    $('details').innerHTML='<div class="detail detailgrid">'+fields.map(([k,v])=>`<div><small>${k}</small><strong>${api.esc(v)}</strong></div>`).join('')+'</div><div class="detail"><strong>备注</strong><p>'+api.esc(r.note||'无')+'</p></div><div class="detail"><strong>转录全文</strong><p>'+api.esc(transcript[0]?.full_text||'尚无转录结果')+'</p></div>';
    if(audioUrl)URL.revokeObjectURL(audioUrl);audioUrl=null;$('listen').pause();$('listen').classList.add('hide');
    if(r.draft_state==='finalized'){try{const blob=await api.request(`/recordings/${id}/audio`);audioUrl=URL.createObjectURL(blob);$('listen').src=audioUrl;$('listen').classList.remove('hide')}catch(error){$('details').innerHTML+='<p class="note">录音读取失败：'+api.esc(error.message)+'</p>'}}
    $('overlay').classList.add('show');
  }
  function renderHierarchy(rows,groups){
    $('breadcrumbs').innerHTML=`<button data-back="0">全部院区</button>${level>0?' / '+api.esc(communities.find(c=>c.id===drillCommunity)?.name||''):''}${level>1?' / '+api.esc(rows.find(t=>t.assigned_user_id===drillDoctor)?.doctor_name||''):''}`;
    if(level<2){
      $('hierarchyHead').innerHTML='<tr><th>名称</th><th>任务</th><th>已完成</th><th>待完成</th><th>完成率</th><th>操作</th></tr>';
      const items=level===0?groups:[...new Map(rows.filter(t=>t.community_id===drillCommunity).map(t=>[t.assigned_user_id,t.doctor_name]))].map(([id,name])=>({id,name,rows:rows.filter(t=>t.assigned_user_id===id)}));
      $('hierarchyBody').innerHTML=items.map(g=>{const done=g.rows.filter(t=>t.status==='completed').length;return `<tr><td>${api.esc(g.name)}</td><td>${g.rows.length}</td><td>${done}</td><td>${g.rows.length-done}</td><td>${Math.round(done/g.rows.length*100)}%</td><td><button class="linkbtn" data-drill="${api.esc(g.id)}">查看</button></td></tr>`}).join('')||'<tr><td colspan="6" class="empty">没有符合条件的数据</td></tr>';
    }else{
      $('hierarchyHead').innerHTML='<tr><th>患者</th><th>编号</th><th>任务状态</th><th>活动</th><th>录音</th><th>操作</th></tr>';
      $('hierarchyBody').innerHTML=rows.filter(t=>t.assigned_user_id===drillDoctor).map(t=>`<tr><td>${api.esc(t.patient_name)}</td><td>${api.esc(t.patient_code)}</td><td>${t.status==='completed'?'已完成':'待完成'}</td><td>${api.esc(t.event_name)}</td><td>${t.effective_record_id?'有':'—'}</td><td>${t.effective_record_id?`<button class="linkbtn" data-detail="${api.esc(t.effective_record_id)}">查看详情</button>`:'—'}</td></tr>`).join('')||'<tr><td colspan="6" class="empty">没有符合条件的数据</td></tr>';
    }
  }
  function renderRecords(rows){
    const ids=new Set(rows.map(t=>t.id)); const visible=records.filter(r=>r.task_ids.some(id=>ids.has(id)));
    $('recordCount').textContent=visible.length+' 条录音'+(visible.length>300?'（显示最近 300 条；导出包含全部）':'');
    const preview=(r,key)=>r.patients.slice(0,3).map(p=>api.esc(p[key])).join('<br>')+(r.patients.length>3?'<br>…':'');
    $('recordBody').innerHTML=visible.slice(0,300).map(r=>`<tr><td>${api.esc(r.id)}</td><td>${api.esc(r.community_name)}</td><td>${api.esc(r.doctor_name)}</td><td>${preview(r,'patient_name')}</td><td>${preview(r,'patient_code')}</td><td>${r.patients.length}</td><td>${fmt(r.completed_at)}</td><td>${api.esc(r.transcription_status)}</td><td><button class="linkbtn" data-detail="${api.esc(r.id)}">查看详情</button></td></tr>`).join('')||'<tr><td colspan="9" class="empty">没有符合条件的记录</td></tr>';
  }
  async function details(id){
    const r=await api.request('/followups/'+id); const transcripts=await api.request('/followups/'+id+'/transcript');
    const fields=[['记录编号',r.id],['活动',r.event_name],['社区',r.community_name],['医生',r.doctor_name],['随访类型',r.patients.length>1?'多人随访':'单人随访'],['患者人数',r.patients.length],['上传状态',r.upload_status],['转录状态',r.transcription_status],['完成时间',fmt(r.completed_at)],['时长',r.duration_seconds==null?'—':r.duration_seconds+' 秒']];
    $('details').innerHTML='<div class="detail detailgrid">'+fields.map(([k,v])=>`<div><small>${k}</small><strong>${api.esc(v)}</strong></div>`).join('')+'</div>'+`<div class="detail"><strong>参与患者</strong><ol>${r.patients.map(p=>`<li>${api.esc(p.patient_name)} · ${api.esc(p.patient_code)}</li>`).join('')}</ol></div><div class="detail"><strong>备注</strong><p>${api.esc(r.note||'无')}</p></div><div class="detail"><strong>转录文本</strong><p>${api.esc(transcripts[0]?.full_text||r.transcription_error||'尚无转录结果')}</p>${transcripts.map(t=>`<small>版本 ${t.version} · ${api.esc(t.model_version)}</small>`).join('<br>')}</div>`+(r.transcription_status==='failed'?`<button class="ghost" id="retryTranscription">重新转录</button>`:'');
    if(audioUrl)URL.revokeObjectURL(audioUrl); audioUrl=null; $('listen').pause();$('listen').classList.add('hide');
    if(r.upload_status==='uploaded'){
      try{const blob=await api.request('/followups/'+id+'/audio');audioUrl=URL.createObjectURL(blob);$('listen').src=audioUrl;$('listen').classList.remove('hide')}catch(e){$('details').innerHTML+=`<p class="note">音频读取失败：${api.esc(e.message)}</p>`}
    }
    $('overlay').classList.add('show');
    if($('retryTranscription'))$('retryTranscription').onclick=async()=>{try{await api.request(`/followups/${id}/retry-transcription`,{method:'POST'});await load();await details(id)}catch(e){alert(e.message)}};
  }
  document.querySelectorAll('[data-go]').forEach(b=>b.onclick=()=>{page=b.dataset.go;['overview','hierarchy','records','groups','config'].forEach(id=>$(id).classList.toggle('hide',id!==page));document.querySelectorAll('[data-go]').forEach(x=>x.classList.toggle('active',x===b));$('pageTitle').textContent={overview:'随访任务完成情况',hierarchy:'院区 / 医生 / 患者分层看板',records:'随访记录与档案',groups:'团体活动录音与转录',config:'活动与任务配置'}[page]});
  $('hierarchy').onclick=e=>{const detail=e.target.closest('[data-detail]'),drill=e.target.closest('[data-drill]'),back=e.target.closest('[data-back]');if(detail)details(detail.dataset.detail);else if(back){level=+back.dataset.back;render()}else if(drill){if(level===0){drillCommunity=drill.dataset.drill;level=1}else if(level===1){drillDoctor=drill.dataset.drill;level=2}render()}};
  $('records').onclick=e=>{const b=e.target.closest('[data-detail]');if(b)details(b.dataset.detail)};
  $('groups').onclick=e=>{const b=e.target.closest('[data-group]');if(b)groupDetails(b.dataset.group)};
  [$('groupCommunity'),$('groupRoundFilter'),$('groupStatus')].forEach(el=>el.onchange=renderGroups);
  $('close').onclick=()=>{$('overlay').classList.remove('show');$('listen').pause()};$('overlay').onclick=e=>{if(e.target===$('overlay'))$('close').click()};
  [eventFilter,$('clinicFilter'),$('doctorFilter'),$('statusFilter')].forEach(el=>el.onchange=()=>{if(el===$('clinicFilter'))updateDoctors();level=0;render()});
  $('search').oninput=()=>{level=0;render()}; $('reset').onclick=()=>{[eventFilter,$('clinicFilter'),$('doctorFilter'),$('statusFilter'),$('search')].forEach(el=>el.value='');level=0;updateDoctors();render()};
  $('export').onclick=async()=>{
    const params=new URLSearchParams();
    if(eventFilter.value)params.set('event_id',eventFilter.value);
    if($('clinicFilter').value)params.set('community_id',$('clinicFilter').value);
    if($('doctorFilter').value)params.set('assigned_user_id',$('doctorFilter').value);
    if($('statusFilter').value)params.set('status',$('statusFilter').value);
    if($('search').value.trim())params.set('search',$('search').value.trim());
    try{const blob=await api.request('/followups/export?'+params);const url=URL.createObjectURL(blob),a=document.createElement('a');a.href=url;a.download='followups-'+new Date().toISOString().slice(0,10)+'.csv';a.click();setTimeout(()=>URL.revokeObjectURL(url),5000)}catch(e){alert('导出失败：'+e.message)}
  };
  function message(text,error=false){$('configMessage').textContent=text;$('configMessage').style.color=error?'#bd2732':'#119576'}
  $('eventForm').onsubmit=async e=>{e.preventDefault();try{const created=await api.request('/events',{method:'POST',body:JSON.stringify({name:$('newEventName').value.trim()})});events=await api.request('/events');renderEventOptions(created.id);$('newEventName').value='';message('活动创建成功：'+created.name);await load()}catch(error){message(error.message,true)}};
  $('staffForm').onsubmit=async e=>{e.preventDefault();try{const created=await api.request('/users',{method:'POST',body:JSON.stringify({community_id:$('staffCommunity').value,username:$('staffUsername').value.trim(),display_name:$('staffDisplayName').value.trim()})});message('医护人员已创建：'+created.username)}catch(error){message(error.message,true)}};
  $('importForm').onsubmit=async e=>{e.preventDefault();const file=$('importFile').files[0];if(!file)return;const body=new FormData();body.append('event_id',$('importEvent').value);body.append('file',file);try{const result=await api.request('/tasks/import',{method:'POST',body});message(`导入完成：新增患者 ${result.created_patients}，新增任务 ${result.created_tasks}，跳过已有任务 ${result.skipped_tasks}`);$('importFile').value='';await load()}catch(error){message(error.message,true)}};
  $('downloadTemplate').onclick=()=>{const csv='\ufeffcommunity_code,patient_code,patient_name,doctor_username,sex,age\r\n';const url=URL.createObjectURL(new Blob([csv],{type:'text/csv;charset=utf-8'}));const a=document.createElement('a');a.href=url;a.download='followup_tasks_template.csv';a.click();setTimeout(()=>URL.revokeObjectURL(url),5000)};
  document.querySelector('[data-go="overview"]').click(); await load();
})();
