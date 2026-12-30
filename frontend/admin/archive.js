function setupArchive(reload) {
  const api=FollowupAPI, esc=api.esc, $=id=>document.getElementById(id);
  const dialog=document.createElement('dialog');
  dialog.id='archiveEditor';
  document.body.append(dialog);
  let url, busy=false;
  const fmt=t=>new Date(t).toLocaleString('zh-CN',{hour12:false});
  const req=(path,body)=>api.request('/archive/'+path,body?{method:'POST',body:JSON.stringify(body)}:{});
  const button=(s,attr='')=>`<button type="button" class="ghost" ${attr}>${s}</button>`;
  const opt=(v,label)=>`<option value="${esc(v)}">${esc(label)}</option>`;
  const field=(name,id)=>`<label>${name}<select id="${id}"></select></label>`;
  const run=async fn=>{
    if(busy)return;
    busy=true;
    try{await fn()}catch(e){alert(e.message)}finally{busy=false}
  };
  function clear(){if(url)URL.revokeObjectURL(url);url=null}
  dialog.onclose=clear;
  dialog.oncancel=e=>{if(busy)e.preventDefault()};
  function show(title,html){
    clear();
    dialog.innerHTML=`<header><strong>${title}</strong>${button('关闭','id="arcClose"')}</header>${html}`;
    $('arcClose').onclick=()=>{if(!busy)dialog.close()};
    if(!dialog.open)dialog.showModal();
    dialog.scrollTop=0;
  }
  function listen(blob){
    clear();url=URL.createObjectURL(blob);$('arcPlayer').src=url;
  }
  const roster=r=>r.kind==='group'?'第 '+r.group_round+' 场':r.patients.map(p=>p.patient_name+' '+p.patient_code).join('、');
  async function change(r,action,extra={}){
    await req('item/'+r.id,{revision:r.revision,action,...extra});
    await reload();
  }
  async function trash(){
    const rows=await req('trash');
    show('回收站 · 长期保留',rows.map((r,i)=>`<article><b>${esc(roster(r))}</b>　${esc(r.doctor)}<p>实际时间 ${fmt(r.actual)} · 删除于 ${fmt(r.deleted_at)}</p>
      ${button('预览','data-show="'+i+'"')} ${button('恢复','data-restore="'+i+'"')} ${button('彻底删除','data-purge="'+i+'" style="color:#b53535"')}</article>`).join('')||'<p>回收站为空</p>');
    for(const el of dialog.querySelectorAll('[data-show]'))el.onclick=()=>run(()=>versions(rows[el.dataset.show].id));
    for(const el of dialog.querySelectorAll('[data-restore]'))el.onclick=()=>run(async()=>{
      const r=rows[el.dataset.restore];
      if(confirm('恢复 '+roster(r)+' 并重新计入统计？')){await change(r,'恢复');await trash()}
    });
    for(const el of dialog.querySelectorAll('[data-purge]'))el.onclick=()=>run(async()=>{
      const r=rows[el.dataset.purge];
      if(confirm('永久清除 '+roster(r)+' 的录音和全部版本？')&&confirm('此操作无法恢复，确认彻底删除？')){
        await change(r,'彻底删除',{confirm:r.id});await trash()
      }
    });
  }
  async function versions(id){
    const r=await req('item/'+id), current=r.versions.filter(t=>t.v>r.floor);
    const selected=r.selected||current[0]?.v;
    show('音频、转录和修改历史',`<p>${esc(roster(r))} · ${esc(r.doctor)} · 归档于 ${fmt(r.archived)}</p>
      <audio controls id="arcPlayer"></audio><p id="playInfo">当前音频</p>
      ${r.deleted_at?button('返回回收站','id="backTrash"'):`<label>校正当前音频的转录全文<textarea id="manualText" rows="6"></textarea></label>
      ${button('保存人工校正版','id="correctText"')} ${button('重新转录','id="retryAudio"')}`}
      <h3>转录版本</h3>${r.versions.map(t=>`<details><summary>V${t.v} · ${esc(t.model)} · ${fmt(t.at)} ${t.v===selected?' · 当前采用':t.v<=r.floor?' · 旧音频':''}</summary><p>${esc(t.text)}</p>${!r.deleted_at&&t.v>r.floor&&t.v!==selected?button('采用此版','data-adopt="'+t.v+'"'):''}</details>`).join('')||'暂无转录'}
      <h3>修改历史</h3>${r.history.map((h,i)=>`<article>${fmt(h.at)}　${esc(h.by)} · ${esc(h.action)}
      ${h.before?`<p>修改前　${esc(h.before.doctor)} · ${esc(roster(h.before))} · ${fmt(h.before.actual)}　${esc(h.before.note||'')}</p>`:''}
      ${h.action==='替换音频'?button('播放替换前音频','data-old="'+i+'"'):''}</article>`).reverse().join('')||'暂无变更'}`);
    const play=async i=>{
      listen(await req('item/'+id+'/media?revision='+i));
      $('playInfo').textContent=i<0?'当前音频':'历史音频 · '+fmt(r.history[i].at)+' 替换前';
      $('arcPlayer').scrollIntoView({block:'center'});
    };
    for(const el of dialog.querySelectorAll('[data-old]'))el.onclick=()=>run(()=>play(+el.dataset.old));
    if(r.deleted_at)$('backTrash').onclick=()=>run(trash);
    else{
      $('manualText').value=current.find(t=>t.v===selected)?.text||'';
      $('correctText').onclick=()=>run(async()=>{await change(r,'校正',{text:$('manualText').value});await versions(id)});
      $('retryAudio').onclick=()=>run(async()=>{
        await api.request('/followups/'+id+'/retry-transcription',{method:'POST'});
        await reload();alert('已排队，人工校正版保持不变')
      });
      for(const el of dialog.querySelectorAll('[data-adopt]'))el.onclick=()=>run(async()=>{
        await change(r,'采用',{version:+el.dataset.adopt});await versions(id)
      });
    }
    await play(-1);
  }
  async function edit(id,kind){
    const [r,sites,staff,tasks]=await Promise.all([id?req('item/'+id):null,api.request('/communities'),api.request('/users'),api.request('/tasks')]);
    const chosen=new Set(r?.task_ids||[]), byId=new Map(tasks.map(t=>[t.id,t]));
    const center=s=>s.name.includes('·')?s.name.split('·')[0]:'其他';
    show(id?'编辑记录':'新增记录',`<form id="arcForm"><fieldset id="arcFields">
      <div class="arcGrid"><label>记录栏目<select id="kindA"><option value="patient">患者随访</option><option value="group">团体活动</option></select></label>
      <label>实际发生时间（北京时间）<input type="datetime-local" step="1" required id="dateA"></label>
      ${field('中心','centerA')}${field('服务站','siteA')}${field('实际医护','staffA')}${field('团体场次','roundA')}${field('随访活动','eventA')}</div>
      <section id="pickerA"><input id="searchA" placeholder="搜索姓名或编号" aria-label="搜索姓名或编号"><div id="listA" class="arcGrid"></div><b id="chosenA"></b> ${button('清空','id="clearA"')}</section>
      <label>${id?'替换音频（留空保留原音频及转录）':'上传音频'}<input id="fileA" type="file" accept="audio/*,.m4a,.mp3,.wav,.webm,.aac,.ogg,.flac" ${id?'':'required'}></label>
      <audio controls id="arcPlayer"></audio><label>备注<textarea id="noteA" maxlength="4000"></textarea></label>
      <label><input type="checkbox" required> 已核对人员及录音授权</label>
      <aside id="impactA"></aside></fieldset><footer><span id="stateA" role="status"></span><button class="primary" id="saveA">确认保存</button></footer></form>`);
    const val=k=>$(k+'A').value;
    const options=(k,items,initial)=>{
      const el=$(k+'A');
      el.innerHTML=items.map(([v,l])=>opt(v,l)).join('');
      if(initial)el.value=initial;
    };
    $('kindA').value=r?.kind||kind;
    $('noteA').value=r?.note||'';
    $('dateA').value=new Date((r?Date.parse(r.actual):Date.now())+28800000).toISOString().slice(0,19);
    options('round',[1,2,3,4,5].map(i=>[i,'第 '+i+' 场']),r?.group_round);
    options('center',[...new Set(sites.map(center))].map(c=>[c,c]),r&&center(sites.find(s=>s.id===r.community_id)));
    function sitesForCenter(init){
      options('site',sites.filter(s=>center(s)===val('center')).map(s=>[s.id,s.name]),init&&r?.community_id);
      staffForSite(init)
    }
    function staffForSite(init){
      options('staff',staff.filter(u=>u.community_id===val('site')).map(u=>[u.id,u.display_name]),init&&r?.staff_id);
      eventsForStaff(init)
    }
    const available=()=>tasks.filter(t=>t.community_id===val('site')&&t.doctors.some(d=>d.id===val('staff')));
    function eventsForStaff(init){
      options('event',[...new Map(available().map(t=>[t.event_id,t.event_name]))],init&&byId.get(r?.task_ids[0])?.event_id);
      if(!init)chosen.clear();
      render()
    }
    function render(){
      const group=val('kind')==='group',q=val('search').trim().toLowerCase();
      $('roundA').parentElement.hidden=!group;$('eventA').parentElement.hidden=group;$('pickerA').hidden=group;
      $('listA').innerHTML=available().filter(t=>t.event_id===val('event')&&(t.patient_name+t.patient_code).toLowerCase().includes(q)).map(t=>`<label><input type="checkbox" value="${esc(t.id)}" ${chosen.has(t.id)?'checked':''}> ${esc(t.patient_name)} · ${esc(t.patient_code)} (${t.actual_visits} 次)</label>`).join('')||'无匹配患者';
      $('chosenA').textContent='已选 '+chosen.size+' 人 · '+[...chosen].map(i=>byId.get(i)?.patient_name).join('、');
      const affected=new Map();
      function delta(i,k){
        const t=byId.get(i);if(!t)return;
        const v=affected.get(t.patient_id)||{t,n:0};v.n+=k;affected.set(t.patient_id,v)
      }
      r?.task_ids.forEach(i=>delta(i,-1));if(!group)chosen.forEach(i=>delta(i,1));
      const lines=[...affected.values()].filter(v=>v.n).map(({t,n})=>t.patient_name+' '+t.patient_code+'　'+t.actual_visits+' → '+(t.actual_visits+n)+' 次 · 质控 '+Math.min(6,t.actual_visits+n)+'/6');
      $('impactA').textContent=(group?'团体活动 · 第 '+val('round')+' 场':'患者随访 · '+chosen.size+' 人')+' ｜ '+($('staffA').selectedOptions[0]?.text||'未选择医护')+'\n'+(lines.join('\n')||'患者次数不变')
    }
    $('centerA').onchange=()=>sitesForCenter(false);$('siteA').onchange=()=>staffForSite(false);
    $('staffA').onchange=()=>eventsForStaff(false);$('eventA').onchange=$('clearA').onclick=()=>{chosen.clear();render()};
    $('searchA').oninput=$('kindA').onchange=$('roundA').onchange=render;
    $('listA').onchange=e=>{chosen[e.target.checked?'add':'delete'](e.target.value);render()};
    sitesForCenter(true);
    let batch,hashes=[];
    $('fileA').onchange=()=>{
      batch=crypto.randomUUID();hashes=[];
      const file=$('fileA').files[0];if(file)listen(file);else $('arcPlayer').removeAttribute('src')
    };
    $('arcForm').onsubmit=e=>{
      e.preventDefault();
      run(async()=>{
        const group=val('kind')==='group',file=$('fileA').files[0];
        if(!val('staff')||(!group&&!chosen.size))throw Error('请核对医护和患者名单');
        if(file&&(!file.size||file.size>512*1024*1024))throw Error('文件为空或超过 512 MB');
        if(!confirm($('impactA').textContent+(file?'\n上传后将自动转录。':'')+'\n确认保存？'))return;
        $('arcFields').disabled=$('saveA').disabled=true;
        try{
          if(file){
            const size=4194304,count=Math.ceil(file.size/size);
            for(let i=hashes.length;i<count;i++){
              $('stateA').textContent='同步片段 '+(i+1)+' / '+count;
              const part=file.slice(i*size,(i+1)*size);
              const result=await api.request('/archive/upload/'+batch+'/'+i,{method:'PUT',body:part});
              hashes.push(result.sha256)
            }
          }
          $('stateA').textContent='正在归档…';
          await req('save',{rid:id||null,revision:r?.revision||0,staff_id:val('staff'),community_id:val('site'),actual:val('date')+'+08:00',kind:val('kind'),task_ids:group?[]:[...chosen],group_round:group?+val('round'):null,note:val('note'),batch:file?batch:null,hashes,consent:true});
          dialog.close();await reload();document.querySelector('[data-go="'+(group?'groups':'records')+'"]').click()
        }finally{$('arcFields').disabled=$('saveA').disabled=false;$('stateA').textContent=''}
      })
    };
    if(id)listen(await req('item/'+id+'/media'));
  }
  $('trashNav').onclick=()=>run(trash);
  document.addEventListener('click',e=>{
    const b=e.target.closest('[data-new],[data-edit],[data-version],[data-trash]');
    if(!b)return;
    run(async()=>{
      const {edit:id,version,trash:rid}=b.dataset;
      if(version)return versions(version);
      if(!rid)return edit(id,b.dataset.new);
      const r=await req('item/'+rid);
      if(confirm(roster(r)+' · '+fmt(r.actual)+'\n移入回收站并撤销该记录的统计？'))await change(r,'删除')
    })
  });
}
