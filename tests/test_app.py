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
            for table in ("session_details","upload_sessions","mfa_enrollments","recovery_codes","requests","folders","direct_grants","links","grants","members","files","groups","users","audit","sessions","attempts","site_settings","file_acl","group_file_acl","folder_acl","group_folder_acl"):
                db.execute("DELETE FROM "+table)
            for name,role in (("admin","admin"),("alice","user"),("bob","user")):
                db.execute("INSERT INTO users(username,password,role) VALUES(?,?,?)",(name,generate_password_hash("test-password-123"),role))
        for path in Path(os.environ["OT_FILES"]).iterdir():
            if path.is_file() or path.is_symlink():
                path.unlink()
            elif path.name==".staging":
                for staged in path.iterdir():
                    staged.unlink()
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
    def test_trash_favorite_sessions(self):
        alice=self.login("alice")
        bob=self.login("bob")
        fid=self.upload(alice)
        path="/files/"+fid
        self.assertEqual(self.post(alice,path+"/favorite",{}).status_code,302)
        self.assertIn(b"hello.txt",alice.get("/?view=favorites").data)
        self.assertEqual(self.post(alice,path,{"action":"trash"},path).status_code,302)
        self.assertEqual(alice.get(path+"/download").status_code,404)
        self.assertEqual(self.post(bob,"/trash",{"action":"restore","fid":fid}).status_code,403)
        self.assertEqual(self.post(alice,"/trash",{"action":"restore","fid":fid},"/trash").status_code,302)
        self.assertEqual(alice.get(path+"/download").data,b"hello world")
        cookie=alice.get_cookie("session").value
        self.assertEqual(self.post(alice,"/logout",{}).status_code,302)
        replay=app.test_client()
        replay.set_cookie("session",cookie)
        self.assertEqual(replay.get(path+"/download").status_code,401)

    def test_multi_upload_and_audit(self):
        alice=self.login("alice")
        res=self.post(alice,"/upload",{"file":[(io.BytesIO(b"a"),"a.txt"),(io.BytesIO(b"b"),"b.txt")]})
        self.assertEqual(res.status_code,302)
        self.assertIn(b"a.txt",alice.get("/").data)
        self.assertIn(b"b.txt",alice.get("/").data)
        self.assertEqual(alice.get("/admin/audit.csv").status_code,403)
        admin=self.login("admin")
        self.assertIn(b"upload",admin.get("/admin/audit.csv").data)

    def test_direct_shares_preview_zip_folders(self):
        alice=self.login("alice")
        bob=self.login("bob")
        fid=self.upload(alice)
        path="/files/"+fid
        with connect() as db:
            uid=db.execute("SELECT id FROM users WHERE username='bob'").fetchone()[0]
        self.assertEqual(self.post(alice,"/folders",{"folder":"Empty"}).status_code,302)
        self.assertIn(b"Empty",alice.get("/").data)
        self.assertEqual(self.post(alice,"/folders/delete",{"folder":"Work"}).status_code,409)
        self.assertEqual(bob.get(path+"/preview").status_code,403)
        self.assertEqual(self.post(alice,path,{"action":"grant_user","uid":uid},path).status_code,302)
        self.assertIn(b"hello world",bob.get(path+"/preview").data)
        self.assertEqual(bob.get(path+"/download").data,b"hello world")
        archive=self.post(bob,"/files/zip",{"fid":fid})
        import zipfile
        with zipfile.ZipFile(io.BytesIO(archive.data)) as z:
            self.assertEqual(z.read("01-hello.txt"),b"hello world")
        self.assertEqual(self.post(alice,path,{"action":"trash"},path).status_code,302)
        self.assertEqual(self.post(alice,"/trash",{"action":"restore","fid":fid},"/trash").status_code,302)
        self.assertEqual(bob.get(path+"/download").status_code,403)

    def test_external_requests(self):
        alice=self.login("alice")
        self.assertEqual(self.post(alice,"/requests",{"action":"create","title":"Documents","folder":"Incoming","days":"2","limit":"1","password":"request-password-123"},"/requests").status_code,302)
        with connect() as db:
            token=db.execute("SELECT token FROM requests").fetchone()[0]
        path="/r/"+token
        self.assertEqual(self.post(self.c,path,{"password":"wrong","file":(io.BytesIO(b"x"),"no.txt")},path).status_code,403)
        self.assertEqual(self.post(self.c,path,{"password":"request-password-123","file":(io.BytesIO(b"document"),"yes.txt")},path).status_code,200)
        self.assertIn(b"yes.txt",alice.get("/").data)
        self.assertNotIn(b"no.txt",alice.get("/").data)
        self.assertEqual(self.post(alice,"/requests",{"action":"revoke","token":token},"/requests").status_code,302)
        self.assertEqual(self.c.get(path).status_code,404)

    def test_security_headers_and_health_version(self):
        r=self.c.get("/healthz")
        self.assertEqual(r.status_code,200)
        self.assertEqual(r.json["version"],__import__("app").APP_VERSION)
        login=self.c.get("/login")
        self.assertIn("Content-Security-Policy",login.headers)
        self.assertEqual(login.headers["X-Frame-Options"],"DENY")
        self.assertIn("X-Request-ID",login.headers)
        self.assertEqual(self.c.get("/robots.txt").status_code,200)
        self.assertEqual(self.c.get("/.well-known/security.txt").status_code,200)

    def test_recovery_code_is_one_time(self):
        import pyotp
        with connect() as db:
            uid=db.execute("SELECT id FROM users WHERE username='alice'").fetchone()[0]
            secret=pyotp.random_base32()
            db.execute("UPDATE users SET totp=? WHERE id=?",(secret,uid))
            from app import recovery_hash
            db.execute("INSERT INTO recovery_codes VALUES(?,?,?)",(uid,recovery_hash(uid,"abcde-f0123-45678-9abcd"),0))
        c=app.test_client()
        self.assertEqual(c.post("/login",data={"username":"alice","password":"test-password-123","csrf":self.csrf(c)}).status_code,302)
        self.assertEqual(c.post("/mfa-login",data={"code":"abcde-f0123-45678-9abcd","csrf":self.csrf(c,"/mfa-login")}).status_code,302)
        c2=app.test_client()
        self.assertEqual(c2.post("/login",data={"username":"alice","password":"test-password-123","csrf":self.csrf(c2)}).status_code,302)
        self.assertEqual(c2.post("/mfa-login",data={"code":"abcde-f0123-45678-9abcd","csrf":self.csrf(c2,"/mfa-login")}).status_code,302)
        self.assertIn(b"C\xc3\xb3digo inv\xc3\xa1lido",c2.get("/mfa-login").data)

    def test_security_policies_and_mfa_qr(self):
        admin=self.login("admin")
        alice=self.login("alice")
        bob=self.login("bob")
        fid=self.upload(alice)
        path="/files/"+fid
        self.assertEqual(self.post(bob,"/admin/settings",{"current_password":"test-password-123"}).status_code,403)
        self.assertEqual(self.post(admin,"/admin/settings",{"current_password":"bad"},"/admin/settings").status_code,403)
        settings={"current_password":"test-password-123","workspace_name":"Cirvianum","max_link_days":"2","max_request_days":"5",
                  "max_upload_mb":"10","default_quota_mib":"500","allow_uploads":"on","allow_group_sharing":"on",
                  "admin_file_access":"on","allow_file_requests":"on","allow_public_links":"on","require_link_password":"on"}
        self.assertEqual(self.post(admin,"/admin/settings",settings,"/admin/settings").status_code,302)
        self.assertIn(b"Cirvianum",admin.get("/admin/settings").data)
        self.assertEqual(self.post(alice,path,{"action":"share","days":"3"},path).status_code,400)
        self.assertEqual(self.post(alice,path,{"action":"share","days":"1"},path).status_code,400)
        self.assertEqual(self.post(alice,path,{"action":"grant_user","uid":3},path).status_code,403)
        settings["allow_direct_sharing"]="on"
        self.assertEqual(self.post(admin,"/admin/settings",settings,"/admin/settings").status_code,302)
        self.assertEqual(self.post(alice,path,{"action":"grant_user","uid":3},path).status_code,302)
        self.assertEqual(bob.get(path+"/download").status_code,200)
        settings.pop("allow_direct_sharing")
        self.assertEqual(self.post(admin,"/admin/settings",settings,"/admin/settings").status_code,302)
        self.assertEqual(bob.get(path+"/download").status_code,403)
        settings["allow_direct_sharing"]="on"
        settings["admin_file_access"]="on"
        self.assertEqual(self.post(admin,"/admin/settings",settings,"/admin/settings").status_code,302)
        settings.pop("admin_file_access")
        self.assertEqual(self.post(admin,"/admin/settings",settings,"/admin/settings").status_code,302)
        self.assertEqual(admin.get(path+"/download").status_code,403)
        self.assertEqual(self.c.get("/account/mfa/qr.svg").status_code,401)
        self.assertEqual(bob.get("/s/nonexistent").status_code,404)
        self.assertEqual(alice.get("/account/mfa/qr.svg").status_code,404)
        self.assertEqual(self.post(alice,"/account",{"current":"test-password-123","action":"mfa_start"},"/account").status_code,302)
        qr=alice.get("/account/mfa/qr.svg")
        self.assertEqual(qr.status_code,200)
        self.assertIn(b"<svg",qr.data)
        self.assertEqual(qr.mimetype,"image/svg+xml")
        self.assertEqual(qr.headers["Cache-Control"],"no-store")
        with connect() as db:
            db.execute("UPDATE mfa_enrollments SET expires=0 WHERE user_id=(SELECT id FROM users WHERE username='alice')")
        self.assertEqual(alice.get("/account/mfa/qr.svg").status_code,404)

    def test_file_acl_and_inherited_folder_permissions(self):
        alice=self.login("alice")
        bob=self.login("bob")
        admin=self.login("admin")
        fid=self.upload(alice)
        p="/files/"+fid
        self.assertEqual(self.post(bob,p,{"action":"rename","name":"wrong.txt","folder":"Work"}).status_code,403)
        self.assertEqual(self.post(alice,"/folders/permissions",{"folder":"Work","action":"grant","subject":"user","subject_id":"3","role":"editor"},"/folders/permissions?folder=Work").status_code,302)
        self.assertEqual(bob.get(p+"/download").data,b"hello world")
        self.assertEqual(self.post(bob,p,{"action":"rename","name":"new.txt","folder":"Else"},p).status_code,403)
        self.assertEqual(self.post(bob,p,{"action":"rename","name":"new.txt","folder":"Work"},p).status_code,302)
        self.assertEqual(self.post(bob,p,{"action":"trash"},p).status_code,403)
        self.assertEqual(self.post(bob,p,{"action":"share","days":"1"},p).status_code,403)
        self.assertEqual(self.post(alice,p,{"action":"set_file_role","subject":"user","subject_id":"3","role":"manager"},p).status_code,302)
        self.assertEqual(self.post(bob,p,{"action":"share","days":"1","limit":"0"},p).status_code,302)
        self.assertEqual(self.post(alice,p,{"action":"remove_file_role","subject":"user","subject_id":"3"},p).status_code,302)
        # Editor grant from the folder remains; no privilege escalation through revocation.
        self.assertEqual(self.post(bob,p,{"action":"trash"},p).status_code,403)
        self.assertEqual(self.post(alice,"/folders/permissions",{"folder":"Work","action":"revoke","subject":"user","subject_id":"3"},"/folders/permissions?folder=Work").status_code,302)
        self.assertEqual(bob.get(p+"/download").status_code,403)
        self.assertEqual(admin.get(p+"/download").data,b"hello world")

    def test_upload_checksum_and_integrity(self):
        import hashlib
        from app import doctor
        alice=self.login("alice")
        fid=self.upload(alice)
        with connect() as db:
            row=db.execute("SELECT sha256,size FROM files WHERE id=?",(fid,)).fetchone()
        self.assertEqual(row["sha256"],hashlib.sha256(b"hello world").hexdigest())
        self.assertEqual(row["size"],11)
        doctor()
        (Path(os.environ["OT_FILES"])/fid).write_bytes(b"edited")
        with self.assertRaises(SystemExit) as caught:doctor()
        self.assertEqual(caught.exception.code,2)

    def test_antivirus_fail_closed(self):
        from unittest.mock import patch,Mock
        alice=self.login("alice")
        with patch.dict(os.environ,{"OT_AV_REQUIRED":"1"}):
            with patch("app.shutil.which",return_value="/usr/bin/clamdscan"):
                with patch("app.subprocess.run",return_value=Mock(returncode=1)) as scanner:
                    response=self.post(alice,"/upload",{"file":(io.BytesIO(b"suspect"),"suspect.txt")})
                    self.assertEqual(response.status_code,422)
                    self.assertTrue(scanner.called)
                    with connect() as db:self.assertEqual(db.execute("SELECT COUNT(*) FROM files").fetchone()[0],0)
                    self.assertFalse(any(p.is_file() for p in Path(os.environ["OT_FILES"]).iterdir()))
            with patch("app.shutil.which",return_value=None):
                response=self.post(alice,"/upload",{"file":(io.BytesIO(b"anything"),"other.txt")})
                self.assertEqual(response.status_code,503)

    def test_mfa_enrollment_encrypted_at_rest(self):
        import pyotp
        from app import reveal_totp
        alice=self.login("alice")
        self.assertEqual(self.post(alice,"/account",{"action":"mfa_start","current":"test-password-123"},"/account").status_code,302)
        with connect() as db:
            pending=db.execute("SELECT secret FROM mfa_enrollments").fetchone()["secret"]
        self.assertTrue(pending.startswith("fernet:"))
        plain=reveal_totp(pending)
        self.assertTrue(plain and plain!=pending)
        self.assertNotIn(plain.encode(),alice.get_cookie("session").value.encode())
        code=pyotp.TOTP(plain).now()
        response=self.post(alice,"/account",{"action":"mfa_enable","code":code,"current":"test-password-123"},"/account")
        self.assertEqual(response.status_code,200)
        with connect() as db:
            saved=db.execute("SELECT totp FROM users WHERE username='alice'").fetchone()["totp"]
            self.assertTrue(saved.startswith("fernet:"))
            self.assertEqual(reveal_totp(saved),plain)
            self.assertIsNone(db.execute("SELECT 1 FROM mfa_enrollments").fetchone())

    def test_resumable_upload_security_and_quota(self):
        alice=self.login("alice")
        bob=self.login("bob")
        start=self.post(alice,"/uploads/start",{"filename":"large.bin","folder":"Work","size":"7"})
        self.assertEqual(start.status_code,200)
        sid=start.json["id"]
        self.assertEqual(bob.get("/uploads/"+sid+"/status").status_code,404)
        self.assertEqual(self.post(bob,"/uploads/"+sid+"/chunk",{"offset":"0","chunk":(io.BytesIO(b"abc"),"x.bin")}).status_code,404)
        first=self.post(alice,"/uploads/"+sid+"/chunk",{"offset":"0","chunk":(io.BytesIO(b"abc"),"x.bin")})
        self.assertEqual(first.status_code,200)
        self.assertEqual(first.json["offset"],3)
        conflict=self.post(alice,"/uploads/"+sid+"/chunk",{"offset":"0","chunk":(io.BytesIO(b"ab"),"x.bin")})
        self.assertEqual(conflict.status_code,409)
        self.assertEqual(conflict.json["offset"],3)
        second=self.post(alice,"/uploads/"+sid+"/chunk",{"offset":"3","chunk":(io.BytesIO(b"defg"),"x.bin")})
        self.assertTrue(second.json["complete"])
        self.assertEqual(alice.get("/files/"+sid+"/download").data,b"abcdefg")
        self.assertEqual(bob.get("/files/"+sid+"/download").status_code,403)
        with connect() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM upload_sessions").fetchone()[0],0)
            self.assertEqual(db.execute("SELECT sha256 FROM files WHERE id=?",(sid,)).fetchone()[0],__import__("hashlib").sha256(b"abcdefg").hexdigest())

    def test_resumable_quota_reserved_and_cancel(self):
        alice=self.login("alice")
        with connect() as db:
            db.execute("UPDATE users SET quota=10 WHERE username='alice'")
        r=self.post(alice,"/uploads/start",{"filename":"one.bin","size":"8"})
        self.assertEqual(r.status_code,200)
        sid=r.json["id"]
        self.assertEqual(self.post(alice,"/uploads/start",{"filename":"two.bin","size":"3"}).status_code,413)
        self.assertEqual(self.post(alice,"/upload",{"file":(io.BytesIO(b"abc"),"three.bin")}).status_code,413)
        self.assertEqual(self.post(alice,"/uploads/"+sid+"/cancel",{}).status_code,200)
        self.assertEqual(self.post(alice,"/uploads/start",{"filename":"two.bin","size":"3"}).status_code,200)

    def test_admin_role_changes_revoke_sessions(self):
        admin=self.login("admin")
        bob=self.login("bob")
        uid=3
        self.assertEqual(self.post(admin,"/admin",{"action":"role","uid":uid,"role":"admin","current_password":"bad"},"/admin").status_code,403)
        self.assertEqual(self.post(admin,"/admin",{"action":"role","uid":1,"role":"user","current_password":"test-password-123"},"/admin").status_code,400)
        self.assertEqual(self.post(admin,"/admin",{"action":"role","uid":uid,"role":"admin","current_password":"test-password-123"},"/admin").status_code,302)
        self.assertEqual(bob.get("/admin").status_code,401)
        promoted=self.login("bob")
        self.assertEqual(promoted.get("/admin").status_code,200)
        self.assertEqual(self.post(admin,"/admin",{"action":"sessions","uid":uid},"/admin").status_code,302)
        self.assertEqual(promoted.get("/admin").status_code,401)
        self.assertEqual(self.post(admin,"/admin",{"action":"role","uid":uid,"role":"user","current_password":"test-password-123"},"/admin").status_code,302)
        again=self.login("bob")
        self.assertEqual(again.get("/admin").status_code,403)

    def test_doctor_finds_orphaned_files(self):
        from app import doctor
        orphan=Path(os.environ["OT_FILES"])/"unexpected-file"
        orphan.write_bytes(b"not registered")
        with self.assertRaises(SystemExit) as caught:doctor()
        self.assertEqual(caught.exception.code,2)
        orphan.unlink()
        doctor()

    def test_individual_session_revocation(self):
        alice=self.login("alice")
        other=self.login("alice")
        bob=self.login("bob")
        from app import digest
        with other.session_transaction() as sess:
            target=digest(sess["sid"])
        with bob.session_transaction() as sess:
            foreign=digest(sess["sid"])
        self.assertIn(b"Otra sesi",alice.get("/account").data)
        self.assertEqual(self.post(alice,"/account",{"action":"revoke_session","session_id":foreign,"current":"test-password-123"},"/account").status_code,404)
        self.assertEqual(self.post(alice,"/account",{"action":"revoke_session","session_id":target,"current":"wrong"},"/account").status_code,403)
        self.assertEqual(self.post(alice,"/account",{"action":"revoke_session","session_id":target,"current":"test-password-123"},"/account").status_code,302)
        self.assertEqual(other.get("/account").status_code,401)
        self.assertEqual(alice.get("/account").status_code,200)
        self.assertEqual(bob.get("/account").status_code,200)

    def test_trash_removes_explicit_acl_and_manager_cannot_purge(self):
        alice=self.login("alice")
        bob=self.login("bob")
        fid=self.upload(alice)
        p="/files/"+fid
        self.assertEqual(self.post(alice,p,{"action":"set_file_role","subject":"user","subject_id":"3","role":"manager"},p).status_code,302)
        self.assertIn(b"Gestionar",bob.get("/").data)
        self.assertEqual(self.post(bob,p,{"action":"delete"},p).status_code,403)
        self.assertEqual(self.post(bob,p,{"action":"trash"},p).status_code,302)
        self.assertEqual(self.post(alice,"/trash",{"action":"restore","fid":fid},"/trash").status_code,302)
        self.assertEqual(bob.get(p+"/download").status_code,403)

    def test_transfer_center_isolated_and_revokes_links(self):
        alice=self.login("alice")
        bob=self.login("bob")
        fid=self.upload(alice)
        p="/files/"+fid
        self.assertEqual(self.post(alice,p,{"action":"share","days":"1","limit":"0"},p).status_code,302)
        start=self.post(alice,"/uploads/start",{"filename":"private-transfer.bin","size":"10"})
        self.assertEqual(start.status_code,200)
        sid=start.json["id"]
        with connect() as db:token=db.execute("SELECT token FROM links").fetchone()[0]
        self.assertIn(b"private-transfer.bin",alice.get("/transfers").data)
        self.assertNotIn(b"private-transfer.bin",bob.get("/transfers").data)
        self.assertNotIn(token.encode(),bob.get("/transfers").data)
        self.assertEqual(self.post(bob,"/transfers/revoke-link",{"token":token},"/transfers").status_code,404)
        self.assertEqual(self.post(alice,"/transfers/revoke-link",{"token":token},"/transfers").status_code,302)
        self.assertEqual(self.c.get("/s/"+token).status_code,404)
        with connect() as db:db.execute("INSERT INTO site_settings VALUES('allow_uploads','0')")
        self.assertEqual(self.post(alice,"/uploads/"+sid+"/cancel",{"return_to":"transfers"},"/transfers").status_code,302)
        with connect() as db:self.assertEqual(db.execute("SELECT COUNT(*) FROM upload_sessions").fetchone()[0],0)

    def test_private_security_notices(self):
        alice=self.login("alice")
        bob=self.login("bob")
        with connect() as db:
            nid=db.execute("SELECT id FROM security_notices WHERE user_id=2 ORDER BY id DESC").fetchone()[0]
        self.assertIn(b"Inicio de sesi",alice.get("/notifications").data)
        self.assertEqual(self.post(bob,"/notifications",{"action":"read","id":nid},"/notifications").status_code,302)
        with connect() as db:self.assertEqual(db.execute("SELECT seen FROM security_notices WHERE id=?",(nid,)).fetchone()[0],0)
        self.assertEqual(self.post(alice,"/notifications",{"action":"read_all"},"/notifications").status_code,302)
        with connect() as db:self.assertEqual(db.execute("SELECT COUNT(*) FROM security_notices WHERE user_id=2 AND seen=0").fetchone()[0],0)
        self.assertEqual(self.c.get("/notifications").status_code,401)

    def test_mfa_enrollment_is_bound_to_session(self):
        alice=self.login("alice")
        other=self.login("alice")
        self.assertEqual(self.post(alice,"/account",{"action":"mfa_start","current":"test-password-123"},"/account").status_code,302)
        self.assertEqual(alice.get("/account/mfa/qr.svg").status_code,200)
        self.assertEqual(other.get("/account/mfa/qr.svg").status_code,404)
        with connect() as db:
            protected=db.execute("SELECT secret FROM mfa_enrollments").fetchone()[0]
        from app import reveal_totp
        import pyotp
        code=pyotp.TOTP(reveal_totp(protected)).now()
        self.assertEqual(self.post(other,"/account",{"action":"mfa_enable","current":"test-password-123","code":code},"/account").status_code,400)
        self.assertEqual(self.post(alice,"/account",{"action":"mfa_enable","current":"test-password-123","code":code},"/account").status_code,200)
        self.assertEqual(other.get("/account").status_code,401)

    def test_password_policy_blocks_existing_request(self):
        alice=self.login("alice")
        self.assertEqual(self.post(alice,"/requests",{"action":"create","title":"Private request","folder":"Work","days":"1","limit":"1"},"/requests").status_code,302)
        with connect() as db:
            token=db.execute("SELECT token FROM requests").fetchone()[0]
            db.execute("INSERT INTO site_settings VALUES('require_request_password','1')")
        self.assertEqual(self.c.get("/r/"+token).status_code,404)

    def test_cli_create_user_and_list(self):
        import contextlib
        from unittest.mock import patch
        from app import cli
        output=io.StringIO()
        with patch("sys.argv",["app.py","create-user"]),patch("builtins.input",return_value="new.worker"),patch("app.getpass",side_effect=["really-long-password-2026","really-long-password-2026"]),contextlib.redirect_stdout(output):
            cli()
        self.assertIn("new.worker",output.getvalue())
        with connect() as db:
            row=db.execute("SELECT password,role,quota FROM users WHERE username=?",
                           ("new.worker",)).fetchone()
            self.assertEqual(row["role"],"user")
            self.assertNotEqual(row["password"],"really-long-password-2026")
            self.assertTrue(row["quota"]>0)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM audit WHERE actor='system-cli' AND action='user_created'").fetchone()[0],1)
        with patch("sys.argv",["app.py","create-user"]),patch("builtins.input",return_value="new.worker"):
            with self.assertRaises(SystemExit) as caught:cli()
        self.assertIn("Ya existe",str(caught.exception))
        output=io.StringIO()
        with patch("sys.argv",["app.py","list-users"]),contextlib.redirect_stdout(output):
            cli()
        self.assertIn("new.worker",output.getvalue())
        self.assertIn("admin",output.getvalue())

    def test_cli_honors_default_quota(self):
        from unittest.mock import patch
        from app import cli
        with connect() as db:
            db.execute("INSERT INTO site_settings(key,value) VALUES('default_quota_mib','256')")
        with patch("sys.argv",["app.py","create-user"]),patch("builtins.input",return_value="helpdesk"),patch("app.getpass",side_effect=["long-test-password-2026","long-test-password-2026"]):
            cli()
        with connect() as db:
            row=db.execute("SELECT quota FROM users WHERE username='helpdesk'").fetchone()
            self.assertEqual(row["quota"],256*1024*1024)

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
