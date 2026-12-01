import os
import tempfile
import unittest
import io
import re
from pathlib import Path

temp = tempfile.TemporaryDirectory()
os.environ.update(OT_DATA=temp.name+"/data",OT_FILES=temp.name+"/files",OT_SECRET="test-secret-"*5,OT_SECURE_COOKIE="0")
from app import app, connect, generate_password_hash

class Tests(unittest.TestCase):
    def setUp(self):
        with connect() as db:
            for table in ("links","grants","members","files","groups","users","audit","attempts"):
                db.execute("DELETE FROM "+table)
            for name,role in (("admin","admin"),("alice","user"),("bob","user")):
                db.execute("INSERT INTO users(username,password,role) VALUES(?,?,?)",(name,generate_password_hash("test-password-123"),role))
        for path in Path(os.environ["OT_FILES"]).iterdir():
            path.unlink()
        self.c=app.test_client()
    def csrf(self,c,path="/login"):
        response=c.get(path)
        self.assertEqual(response.status_code,200)
        return re.search(rb'name="csrf" value="([^"]+)"',response.data).group(1).decode()
    def login(self,name):
        c=app.test_client()
        self.assertEqual(c.post("/login",data={"username":name,"password":"test-password-123","csrf":self.csrf(c)}).status_code,302)
        self.assertEqual(c.get("/").status_code,200)
        return c
    def post(self,c,path,data,csrf_path="/"):
        return c.post(path,data=dict(data,csrf=self.csrf(c,csrf_path)))
    def upload(self,c):
        res=self.post(c,"/upload",{"file":(io.BytesIO(b"hello world"),"hello.txt"),"folder":"Work"})
        self.assertEqual(res.status_code,302)
        with connect() as db:
            return db.execute("SELECT id FROM files").fetchone()[0]
    def test_health(self):
        self.assertEqual(self.c.get("/healthz").status_code,200)
        self.assertEqual(self.c.get("/readyz").status_code,200)
        self.assertEqual(self.c.get("/admin").status_code,401)
        self.assertEqual(self.c.post("/login",data={}).status_code,400)
    def test_files_permissions_and_shares(self):
        alice=self.login("alice")
        bob=self.login("bob")
        fid=self.upload(alice)
        path="/files/"+fid
        self.assertEqual(alice.get(path+"/download").data,b"hello world")
        self.assertEqual(bob.get(path+"/download").status_code,403)
        self.assertEqual(bob.get("/admin").status_code,403)
        self.assertEqual(self.post(alice,path,{"action":"share","days":"1","limit":"1","password":"share-password-123"},path).status_code,302)
        with connect() as db:
            token=db.execute("SELECT token FROM links").fetchone()[0]
        shared="/s/"+token
        self.assertEqual(self.post(self.c,shared,{"password":"wrong"},shared).status_code,302)
        self.assertEqual(self.post(self.c,shared,{"password":"share-password-123"},shared).data,b"hello world")
        self.assertEqual(self.c.get(shared).status_code,404)
        self.assertEqual(self.post(alice,path,{"action":"delete"},path).status_code,302)
        self.assertEqual(alice.get(path+"/download").status_code,404)
    def test_groups_and_quota(self):
        admin=self.login("admin")
        alice=self.login("alice")
        bob=self.login("bob")
        fid=self.upload(alice)
        self.assertEqual(self.post(admin,"/admin",{"action":"group","name":"IT"},"/admin").status_code,302)
        with connect() as db:
            gid=db.execute("SELECT id FROM groups").fetchone()[0]
            uid=db.execute("SELECT id FROM users WHERE username='bob'").fetchone()[0]
        self.assertEqual(self.post(admin,"/admin",{"action":"member","uid":uid,"gid":gid},"/admin").status_code,302)
        path="/files/"+fid
        self.assertEqual(self.post(alice,path,{"action":"grant","group":gid},path).status_code,302)
        self.assertEqual(bob.get(path+"/download").data,b"hello world")
        self.assertEqual(bob.get(path).status_code,403)
        self.assertEqual(self.post(alice,path,{"action":"ungrant","group":gid},path).status_code,302)
        self.assertEqual(bob.get(path+"/download").status_code,403)
        with connect() as db:
            db.execute("UPDATE users SET quota=1 WHERE username='alice'")
        self.assertEqual(self.post(alice,"/upload",{"file":(io.BytesIO(b"abc"),"other.txt")}).status_code,413)

if __name__=="__main__":
    unittest.main()
