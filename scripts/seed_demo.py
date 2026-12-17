import os
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
from sqlalchemy import select
from app.db import SessionLocal
from app.models import PatientCommunity, TaskDoctor, Community, User, Patient, Event, Task
from app.security import hash_password

names = ['东湖','新城','滨河','阳光','长青','南山','北苑','花园','中央公园','青竹','星河','幸福里','金桂','文苑','梧桐','海棠','东城','西城','南湖','北湖','康宁','安泰','和平','新民','解放','人民','春华','秋实','松柏','青松']
family = ['张','李','王','刘','陈','杨','赵','黄','周','吴','徐','孙','胡','朱','高','林']
given = ['晓明','雨桐','建国','雅婷','文杰','佳宁','志远','丽华','志鹏','欣怡','家豪','静雯','志强','悦然','明辉','思远']

def main():
    admin_password = os.environ.get("ADMIN_PASSWORD")
    staff_password = os.environ.get("STAFF_PASSWORD")
    if not admin_password or not staff_password: raise RuntimeError("Set ADMIN_PASSWORD and STAFF_PASSWORD")
    with SessionLocal.begin() as db:
        if db.scalar(select(Event).limit(1)): return
        admin = User(username="aaaguai", display_name="管理员", role="admin", password_hash=hash_password(admin_password))
        event = Event(name="演示随访活动 2026")
        db.add_all([admin, event]); db.flush()
        for i, name in enumerate(names):
            community = Community(code=f"C{i+1:02d}", name=name+"社区卫生服务中心")
            db.add(community); db.flush()
            staff = User(community_id=community.id, username=f"staff{i+1:02d}", display_name="陈医生", role="staff", password_hash=hash_password(staff_password))
            db.add(staff); db.flush()
            for j in range(16):
                patient = Patient(patient_code=f"C{i+1:02d}-P{j+1:02d}", name=family[(j+i)%16]+given[(3*j+i)%16], sex="女" if (j+i)%2 else "男", age=26+(7*j+i*3)%54)
                db.add(patient); db.flush()
                db.add(PatientCommunity(patient_id=patient.id,community_id=community.id))
                db.flush()
                task = Task(event_id=event.id,patient_id=patient.id,community_id=community.id)
                db.add(task)
                db.flush()
                db.add(TaskDoctor(task_id=task.id,user_id=staff.id))

if __name__ == "__main__": main()
