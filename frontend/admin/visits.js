// Task filters select a cohort. Only actual visit metadata attributes work to staff.
const VisitStats = (() => {
  const stages=['未开始','随访中','已达标'];
  const stage=n=>n===6?2:n?1:0;
  const pct=(n,total)=>total?(n*100/total).toFixed(2)+'%':'—';
  const unique=(rows,key)=>[...new Map(rows.map(r=>[r[key],r])).values()];
  function summary(tasks){
    const people=unique(tasks,'patient_id'), bins=Array(7).fill(0);
    let visits=0;
    for(const p of people){bins[p.completed_visits]++;visits+=p.completed_visits}
    const total=people.length,planned=total*6,done=bins[6],pending=bins[0];
    return {people,bins,total,done,pending,ongoing:total-done-pending,planned,visits,left:planned-visits,
      rate:pct(done,total),visitRate:pct(visits,planned)};
  }
  function workload(tasks,history,byDoctor=false,doctorFilter=''){
    const groups=new Map();
    for(const t of tasks){
      const managers=byDoctor?t.doctors:[{id:t.community_id,name:t.community_name}];
      for(const m of managers){
        if(byDoctor&&doctorFilter&&m.id!==doctorFilter)continue;
        if(!groups.has(m.id))groups.set(m.id,{...m,tasks:[],site:t.community_name,actual:0,audio:new Map()});
        groups.get(m.id).tasks.push(t);
      }
    }
    const scope=new Set(tasks.map(t=>t.id));
    for(const v of history){
      if(!scope.has(v.task_id)||doctorFilter&&v.staff_id!==doctorFilter)continue;
      const id=byDoctor?v.staff_id:v.community_id;
      if(!groups.has(id))groups.set(id,{id,name:v.doctor_name,tasks:[],site:v.community_name,actual:0,audio:new Map()});
      const group=groups.get(id);
      group.actual++;
      group.audio.set(v.id,v.duration_seconds||0);
    }
    return [...groups.values()].map(g=>({...g,...summary(g.tasks),recordings:g.audio.size,
      duration:[...g.audio.values()].reduce((a,b)=>a+b,0)}));
  }
  function index(rows){
    const result=new Map();
    for(const row of rows){
      if(!result.has(row.patient_id))result.set(row.patient_id,[]);
      result.get(row.patient_id).push(row);
    }
    return result;
  }
  function patientRows(selected,tasks,history,fmt){
    const columns=['患者编号','姓名','关联站点','负责医生','累计次数','剩余次数','达标状态'];
    for(let i=1;i<=6;i++)for(const k of ['日期','医生','站点','记录编号'])columns.push('第'+i+'次'+k);
    const byPatient=index(tasks),visits=index(history);
    return [columns,...summary(selected).people.map(p=>{
      const all=byPatient.get(p.patient_id), flow=visits.get(p.patient_id)||[];
      const row=[p.patient_code,p.patient_name,unique(all,'community_id').map(t=>t.community_name).join('、'),
        unique(all.flatMap(t=>t.doctors),'id').map(d=>d.name).join('、'),
        p.completed_visits,p.remaining_visits,stages[stage(p.completed_visits)]];
      for(let i=0;i<6;i++){
        const v=flow[i];
        row.push(...(v?[fmt(v.completed_at),v.doctor_name,v.community_name,v.id]:['','','','']));
      }
      return row;
    })];
  }
  function doctorRows(groups){
    return [['站点','医生','管理患者人数','达标人数','随访中','本人随访人次','本人录音数','累计录音时长(秒)'],
      ...groups.map(g=>[g.site,g.name,g.total,g.done,g.ongoing,g.actual,g.recordings,g.duration])];
  }
  function csv(rows){
    const cell=value=>{
      let s=String(value??'');
      if(/^[\s]*[=+@-]/.test(s))s="'"+s;
      return '"'+s.replaceAll('"','""')+'"';
    };
    return '\ufeff'+rows.map(row=>row.map(cell).join(',')).join('\r\n');
  }
  return {summary,workload,index,patientRows,doctorRows,csv,pct,stages,stage};
})();
if(typeof module!=='undefined')module.exports=VisitStats;
