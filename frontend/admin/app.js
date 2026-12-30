(async () => {
  'use strict';
  const api=FollowupAPI,$=id=>document.getElementById(id);
  await api.login('admin');
  setupArchive(load);
  function archiveActions(r){
    if(!r.completed_at)return '';
    const id=api.esc(r.id);
    return `<div class="arcActions"><button class="linkbtn" data-edit="${id}">编辑</button><button class="linkbtn" data-version="${id}">版本</button><button class="linkbtn" data-trash="${id}">删除</button></div>`;
  }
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
  const stats=VisitStats, esc=api.esc;
  let history=[], timelines=new Map();
  const monitor=document.createElement('section');
  monitor.className='panel';
  monitor.setAttribute('aria-live','polite');
  $('overview').before(monitor);
  async function refreshAsr(){
    try{
      const {counts:c,overdue}=await api.request('/dashboard/asr');
      const waiting=(c.queued||0)+(c.retry_wait||0);
      monitor.innerHTML='<strong>录音转录</strong>　等待 '+waiting+'　转录中 '+(c.processing||0)+'　完成 '+(c.completed||0)+'　失败 '+(c.failed||0);
      if(overdue.length){
        const list=document.createElement('details');
        list.innerHTML='<summary style="cursor:pointer;color:#a74409;margin-top:10px">'+overdue.length+' 条录音超过 24 小时未完成转录 · 查看详情</summary>';
        for(const row of overdue){
          const button=document.createElement('button');
          button.className='ghost';
          button.textContent=(row.kind==='group'?'团体活动':'患者随访')+' · '+fmt(row.since)+' 入队 · '+row.id;
          button.onclick=async()=>{
            try{
              if(row.kind==='group'){
                groupRows=await api.request('/recordings');
                await groupDetails(row.id);
              }else await details(row.id);
            }catch(e){alert(e.message)}
          };
          list.append(button);
        }
        monitor.append(list);
      }
    }catch{monitor.textContent='暂时无法获取转录状态，请刷新重试'}
  }
  setInterval(()=>{if(!document.hidden&&!monitor.querySelector('details[open]'))refreshAsr()},60000);
  const doctorFilter=$('doctorFilter'), siteFilter=$('clinicFilter'), statusFilter=$('statusFilter');
  function filtered(){
    const q=$('search').value.trim().toLowerCase(), status=statusFilter.value;
    return tasks.filter(t=>(!eventFilter.value||t.event_id===eventFilter.value)&&
      (!siteFilter.value||t.community_id===siteFilter.value)&&
      (!doctorFilter.value||t.doctors.some(d=>d.id===doctorFilter.value))&&
      (!status||status===t.progress_status||status===String(t.completed_visits))&&
      (!q||[t.community_name,t.patient_code,t.patient_name,...t.doctors.map(d=>d.name)].some(v=>v.toLowerCase().includes(q))));
  }
  function updateDoctors(){
    const old=doctorFilter.value;
    const doctors=tasks.filter(t=>!siteFilter.value||t.community_id===siteFilter.value).flatMap(t=>t.doctors);
    const unique=new Map(doctors.map(d=>[d.id,d.name]));
    doctorFilter.innerHTML='<option value="">全部医生</option>'+[...unique].map(([id,name])=>`<option value="${esc(id)}">${esc(name)}</option>`).join('');
    doctorFilter.value=unique.has(old)?old:'';
  }
  async function load(){
    void refreshAsr();
    $('refresh').disabled=true;
    try{
      const [list,flow,groups]=await Promise.all(['/tasks','/dashboard/visits','/recordings'].map(path=>api.request(path)));
      const archive=[];
      let p=1,total=1;
      while(archive.length<total){
        const result=await api.request(`/followups?page=${p++}&page_size=100`);
        total=result.total;archive.push(...result.items);if(!result.items.length)break;
      }
      tasks=list;history=flow;timelines=stats.index(flow);groupRows=groups;records=archive;
      updateDoctors();render();
    }finally{$('refresh').disabled=false}
  }
  const head=labels=>'<tr>'+labels.map(l=>`<th>${l}</th>`).join('')+'</tr>';
  const empty=n=>`<tr><td class="empty" colspan="${n}">没有符合条件的患者</td></tr>`;
  const siteHeaders=['服务站','管理患者','已达标','随访中','未开始','本站实际人次','患者达标率','操作'];
  function siteRows(groups){
    return groups.map(g=>`<tr><td>${esc(g.name)}</td><td>${g.total}</td><td>${g.done}</td><td>${g.ongoing}</td>
      <td>${g.pending}</td><td>${g.actual}</td><td>${g.rate}<div class="track"><i style="width:${g.rate}"></i></div></td>
      <td><button class="linkbtn" data-site="${esc(g.id)}">查看医生</button></td></tr>`).join('')||empty(8);
  }
  function render(){
    const rows=filtered(), s=stats.summary(rows), order=$('siteOrder').value;
    for(const key of ['total','done','ongoing','pending','planned','visits','left','rate','visitRate']){
      $(key).textContent=s[key].toLocaleString('zh-CN');
    }
    $('visitBar').style.width=s.total?s.visitRate:'0%';
    $('visitHint').textContent=s.total?`已完成 ${s.visits} / ${s.planned} 人次 · 还需 ${s.left} 人次`:'没有符合条件的患者';
    $('chart').innerHTML=s.bins.map((n,i)=>`<button class="bin" data-bin="${i}" ${n?'':'disabled'}>
      <span>${i}/6</span><span class="track"><i style="width:${100*n/Math.max(1,...s.bins)}%"></i></span><strong>${n} 人</strong></button>`).join('');
    const a=100*s.done/(s.total||1),b=100*(s.done+s.ongoing)/(s.total||1);
    $('donutValue').textContent=s.rate;
    $('donut').style.background=`conic-gradient(#119576 0 ${a}%,#3478df ${a}% ${b}%,#ccd8e7 ${b}% 100%)`;
    $('legend').innerHTML=[s.pending,s.ongoing,s.done].map((n,i)=>`<div class="key"><span><i style="background:${['#ccd8e7','#3478df','#119576'][i]}"></i>${stats.stages[i]}</span><b>${n} 人</b>${stats.pct(n,s.total)}</div>`).join('');
    const groups=stats.workload(rows,history,false,doctorFilter.value);
    const value=g=>order==='rate'?g.done/g.total:g[order];
    groups.sort((a,b)=>value(b)-value(a)||a.name.localeCompare(b.name,'zh-CN'));
    $('siteTable').innerHTML='<thead>'+head(siteHeaders)+'</thead><tbody>'+siteRows(groups)+'</tbody>';
    renderHierarchy(rows,groups);renderRecords(rows);renderGroups();
  }
  function renderGroups(){
    const rows=groupRows.filter(r=>(!$('groupCommunity').value||r.community_id===$('groupCommunity').value)&&(!$('groupRoundFilter').value||String(r.group_round)===$('groupRoundFilter').value)&&(!$('groupStatus').value||r.draft_state===$('groupStatus').value));
    $('groupCount').textContent=rows.length+' 场活动';
    $('groupBody').innerHTML=rows.map(r=>`<tr><td>${api.esc(r.community_name)}</td><td>${api.esc(r.doctor_name)}</td><td>第 ${r.group_round} 次</td><td>${fmt(r.completed_at||r.created_at)}</td><td>${r.draft_state==='finalized'?'已归档':r.draft_state==='abandoned'?'已放弃':'未完成'}</td><td>${api.esc(r.transcription_status)}</td><td><button class="linkbtn" data-group="${api.esc(r.id)}">查看</button>${archiveActions(r)}</td></tr>`).join('')||'<tr><td colspan="7" class="empty">暂无团体活动记录</td></tr>';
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
    const site=groups.find(g=>g.id===drillCommunity);
    const doctors=site?stats.workload(site.tasks,history,true,doctorFilter.value):[];
    const doctor=doctors.find(g=>g.id===drillDoctor);
    const matrix=level===3||level===2&&doctor;
    $('breadcrumbs').innerHTML='<button data-back="0">全部站点</button> / <button data-back="3">全部患者</button>'+
      (level===1||level===2?` / <button data-back="1">${esc(site?.name)}</button>`:'')+
      (level===2?` / ${esc(doctor?.name)}`:'');
    const title=$('hierarchyTitle'), thead=$('hierarchyHead'), body=$('hierarchyBody');
    if(matrix){
      const patients=stats.summary(level===3?rows:doctor.tasks).people;
      title.textContent=`患者随访进度 · ${patients.length} 人`;
      thead.innerHTML=head(['患者','编号',...Array.from({length:6},(_,i)=>'第'+(i+1)+'次'),'进度']);
      body.innerHTML=patients.map(p=>{
        const flow=timelines.get(p.patient_id)||[];
        const cells=Array.from({length:6},(_,i)=>{
          const v=flow[i];
          if(!v)return '<td class="vacant">○</td>';
          const tip=[fmt(v.completed_at),v.community_name,v.doctor_name].join(' · ');
          return `<td><button class="visitNode" title="${esc(tip)}" aria-label="第${i+1}次 ${esc(tip)}" data-detail="${esc(v.id)}">✓ ${new Date(v.completed_at).toLocaleDateString('zh-CN',{month:'2-digit',day:'2-digit'})}</button></td>`;
        }).join('');
        return `<tr><td>${esc(p.patient_name)}</td><td>${esc(p.patient_code)}</td>${cells}<td><b>${p.completed_visits}/6</b> 实际 ${flow.length} 次${flow.slice(6).map((v,i)=>`<button class="visitNode" data-detail="${esc(v.id)}">第${i+7}次</button>`).join('')}</td></tr>`;
      }).join('')||empty(9);
    }else if(level===1&&site){
      title.textContent=site.name+' · 医生工作量';
      thead.innerHTML=head(['医生','管理患者','已达标','随访中','未开始','本人随访人次','录音数','录音时长（分）','操作']);
      body.innerHTML=doctors.map(g=>`<tr><td>${esc(g.name)}</td><td>${g.total}</td><td>${g.done}</td><td>${g.ongoing}</td>
        <td>${g.pending}</td><td>${g.actual}</td><td>${g.recordings}</td><td>${(g.duration/60).toFixed(1)}</td>
        <td><button class="linkbtn" data-doctor="${esc(g.id)}">查看患者</button></td></tr>`).join('')||empty(9);
    }else{
      title.textContent='各站点随访情况';
      thead.innerHTML=head(siteHeaders);body.innerHTML=siteRows(groups);
    }
  }
  function renderRecords(rows){
    const ids=new Set(rows.map(t=>t.id)); const visible=records.filter(r=>(!doctorFilter.value||r.staff_id===doctorFilter.value)&&r.task_ids.some(id=>ids.has(id)));
    $('recordCount').textContent=visible.length+' 条录音';
    const preview=(r,key)=>r.patients.slice(0,3).map(p=>api.esc(p[key])).join('<br>')+(r.patients.length>3?'<br>…':'');
    $('recordBody').innerHTML=visible.map(r=>`<tr><td>${api.esc(r.id)}</td><td>${api.esc(r.community_name)}</td><td>${api.esc(r.doctor_name)}</td><td>${preview(r,'patient_name')}</td><td>${preview(r,'patient_code')}</td><td>${r.patients.length}</td><td>${fmt(r.completed_at)}</td><td>${api.esc(r.transcription_status)}</td><td><button class="linkbtn" data-detail="${api.esc(r.id)}">查看详情</button>${archiveActions(r)}</td></tr>`).join('')||'<tr><td colspan="9" class="empty">没有符合条件的记录</td></tr>';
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
  document.querySelectorAll('[data-go]').forEach(b=>b.onclick=()=>{page=b.dataset.go;['overview','hierarchy','records','groups','config'].forEach(id=>$(id).classList.toggle('hide',id!==page));document.querySelectorAll('[data-go]').forEach(x=>x.classList.toggle('active',x===b));$('pageTitle').textContent={overview:'社区随访质量总览',hierarchy:'院区 / 医生 / 患者分层看板',records:'随访记录与档案',groups:'团体活动录音与转录',config:'活动与任务配置'}[page]});
  function drill(e){
    const b=e.target.closest('button');if(!b)return;
    const {detail,bin,site,doctor,back}=b.dataset;
    if(detail)return details(detail);
    if(bin!==undefined){statusFilter.value=bin;level=3}
    else if(site){drillCommunity=site;level=1}
    else if(doctor){drillDoctor=doctor;level=2}
    else if(back!==undefined)level=Number(back);
    else return;
    document.querySelector('[data-go="hierarchy"]').click();render();
  }
  $('overview').onclick=drill;$('hierarchy').onclick=drill;
  $('siteOrder').onchange=render;
  $('refresh').onclick=()=>load().catch(e=>alert(e.message));
  function download(rows,name){
    const url=URL.createObjectURL(new Blob([stats.csv(rows)],{type:'text/csv;charset=utf-8'}));
    const a=document.createElement('a');a.href=url;a.download=name+'-'+new Date().toISOString().slice(0,10)+'.csv';
    a.click();setTimeout(()=>URL.revokeObjectURL(url),5000);
  }
  $('patientCsv').onclick=()=>download(stats.patientRows(filtered(),tasks,history,fmt),'患者随访进度');
  $('doctorCsv').onclick=()=>download(stats.doctorRows(stats.workload(filtered(),history,true,doctorFilter.value)),'医生工作量');
  $('records').onclick=e=>{const b=e.target.closest('[data-detail]');if(b)details(b.dataset.detail)};
  $('groups').onclick=e=>{const b=e.target.closest('[data-group]');if(b)groupDetails(b.dataset.group)};
  [$('groupCommunity'),$('groupRoundFilter'),$('groupStatus')].forEach(el=>el.onchange=renderGroups);
  $('close').onclick=()=>{$('overlay').classList.remove('show');$('listen').pause()};$('overlay').onclick=e=>{if(e.target===$('overlay'))$('close').click()};
  [eventFilter,$('clinicFilter'),$('doctorFilter'),$('statusFilter')].forEach(el=>el.onchange=()=>{if(el===$('clinicFilter'))updateDoctors();level=level===3?3:0;render()});
  $('search').oninput=()=>{level=level===3?3:0;render()}; $('reset').onclick=()=>{[eventFilter,$('clinicFilter'),$('doctorFilter'),$('statusFilter'),$('search')].forEach(el=>el.value='');level=0;updateDoctors();render()};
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
  $('staffForm').onsubmit=async e=>{e.preventDefault();try{const created=await api.request('/users',{method:'POST',body:JSON.stringify({community_id:$('staffCommunity').value,username:$('staffUsername').value.trim(),display_name:$('staffDisplayName').value.trim()})});message('医护人员已创建：'+created.username);await load()}catch(error){message(error.message,true)}};
  $('importForm').onsubmit=async e=>{e.preventDefault();const file=$('importFile').files[0];if(!file)return;const body=new FormData();body.append('event_id',$('importEvent').value);body.append('file',file);try{const result=await api.request('/tasks/import',{method:'POST',body});message(`导入完成：新增患者 ${result.created_patients}，新增任务 ${result.created_tasks}，新增医生分配 ${result.new_assignments}，跳过重复项 ${result.skipped_tasks}`);$('importFile').value='';await load()}catch(error){message(error.message,true)}};
  $('downloadTemplate').onclick=()=>{const csv='\ufeffcommunity_code,patient_code,patient_name,doctor_username,sex,age\r\n';const url=URL.createObjectURL(new Blob([csv],{type:'text/csv;charset=utf-8'}));const a=document.createElement('a');a.href=url;a.download='followup_tasks_template.csv';a.click();setTimeout(()=>URL.revokeObjectURL(url),5000)};
  document.querySelector('[data-go="overview"]').click(); await load();
})();
