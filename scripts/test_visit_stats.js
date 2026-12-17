const test = require('node:test');
const assert = require('node:assert/strict');
const stats = require('../frontend/admin/visits.js');

const doctors = [{id:'a',name:'李医生'},{id:'b',name:'陈医生'}];
const task = (id,patient_id,community_id,n) => ({
  id,patient_id,patient_code:'000'+patient_id,patient_name:'演示'+patient_id,
  community_id,community_name:'站点'+community_id,completed_visits:n,remaining_visits:6-n,
  doctors:community_id===1?doctors:[{id:'c',name:'王医生'}]
});
const tasks = [task('t1',1,1,6),task('t2',1,2,6),task('t3',2,1,1)];
const visits = ['a','b','c','c','c','c','a'].map((staff_id,i)=>{
  const t=tasks[i===6?2:staff_id==='c'?1:0];
  return {id:i===6?'r0':'r'+i,task_id:t.id,patient_id:t.patient_id,staff_id,
    community_id:t.community_id,community_name:t.community_name,doctor_name:staff_id,
    completed_at:i+1,duration_seconds:40};
});
test('global denominator and cross-site progress',()=>{
  const s=stats.summary(tasks);
  assert.deepEqual([s.total,s.done,s.ongoing,s.planned,s.visits,s.left,s.rate,s.visitRate],
    [2,1,1,12,7,5,'50.00%','58.33%']);
  assert.deepEqual(stats.workload(tasks,visits).map(g=>[g.done,g.actual]),[[1,3],[1,4]]);
  assert.equal(stats.summary([]).rate,'—');
});
test('shared recording duration and clinician workload',()=>{
  const groups=stats.workload(tasks,visits,true);
  assert.deepEqual(groups.map(g=>[g.actual,g.recordings,g.duration]),[[2,1,40],[1,1,40],[4,4,160]]);
  assert.deepEqual(stats.doctorRows(groups)[1].slice(2),[2,1,1,2,1,40]);
  assert.equal(stats.workload(tasks,visits,true,'b').length,1);
});
test('filtered patient CSV still has all six visits',()=>{
  const rows=stats.patientRows([tasks[1]],tasks,visits,String);
  assert.equal(rows.length,2);
  assert.equal(rows[1].length,31);
  assert.equal(rows[1][0],'0001');
  assert.equal(rows[1][2],'站点1、站点2');
  assert.equal(rows[1][10],'r0');
  assert.equal(rows[1][30],'r5');
  assert.ok(stats.csv(rows).includes('"0001"'));
  assert.ok(stats.csv([['=1+1']]).includes("'=1+1"));
});
test('reference distribution',()=>{
  const counts=[458,4,2,1,0,1,0];
  const rows=counts.flatMap((k,n)=>Array.from({length:k},(_,i)=>task(i,n+'-'+i,1,n)));
  const s=stats.summary(rows);
  assert.deepEqual(s.bins,counts);
  assert.deepEqual([s.total,s.planned,s.visits,s.left,s.visitRate],[466,2796,16,2780,'0.57%']);
});
