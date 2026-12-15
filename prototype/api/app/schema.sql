CREATE TABLE IF NOT EXISTS users(id varchar(64) primary key, role varchar(16) not null, display_name varchar(100) not null, next_event bigint not null default 0);
CREATE TABLE IF NOT EXISTS identities(token char(64) primary key,user_id varchar(64) not null,csrf char(64) not null,expires_at datetime not null);
CREATE TABLE IF NOT EXISTS subjects(id varchar(64) primary key,code varchar(64) unique not null,name varchar(128) not null,enabled boolean not null default true,sort_order int not null default 0);
CREATE TABLE IF NOT EXISTS teacher_subjects(teacher_id varchar(64),subject_id varchar(64),primary key(teacher_id,subject_id));
CREATE TABLE IF NOT EXISTS sessions(id char(32) primary key,owner_id varchar(64) not null,title varchar(200) not null,subjects json not null,revision int not null default 1,seq bigint not null default 0,state varchar(24) not null default 'active',active_generation_id char(32),active_handoff_id char(32),clarifications int not null default 0,updated_at datetime(6) not null default current_timestamp(6),index(owner_id,updated_at,id));
CREATE TABLE IF NOT EXISTS messages(id char(32) primary key,session_id char(32) not null,revision int not null,seq bigint not null,role varchar(16) not null,content text not null,status varchar(32) not null,citations json,created_at datetime(6) default current_timestamp(6),unique(session_id,seq));
CREATE TABLE IF NOT EXISTS answer_kinds(message_id char(32) primary key, kind varchar(24) not null);
CREATE TABLE IF NOT EXISTS answer_modes(message_id char(32) primary key, mode varchar(32) not null);
CREATE TABLE IF NOT EXISTS generations(id char(32) primary key,session_id char(32) not null,revision int not null,user_message_id char(32) not null,assistant_message_id char(32) not null,subjects json not null,status varchar(32) not null,handoff_id char(32),reason_code varchar(64),events_after bigint not null,deadline datetime(6) not null,queue_deadline datetime(6) not null);
CREATE TABLE IF NOT EXISTS task_jobs(id char(32) primary key,generation_id char(32) unique not null,state varchar(24) not null,version int not null default 1,attempt int not null default 0,token char(32),lease_until datetime(6));
CREATE TABLE IF NOT EXISTS outbox_events(job_id char(32),version int,sent boolean default false,primary key(job_id,version));
CREATE TABLE IF NOT EXISTS handoffs(id char(32) primary key,session_id char(32) not null,revision int not null,subjects json not null,teacher_id varchar(64),status varchar(24) not null,reason_code varchar(64),replied boolean default false,created_at datetime(6) default current_timestamp(6));
CREATE TABLE IF NOT EXISTS events(user_id varchar(64),seq bigint,type varchar(64) not null,payload json not null,created_at datetime(6) default current_timestamp(6),primary key(user_id,seq));
CREATE TABLE IF NOT EXISTS idempotency_records(actor varchar(64),operation varchar(110),key_hash char(64),fingerprint char(64) not null,result json,primary key(actor,operation,key_hash));
CREATE TABLE IF NOT EXISTS feedback(message_id char(32),user_id varchar(64),rating varchar(16),reason text,primary key(message_id,user_id));
CREATE TABLE IF NOT EXISTS dispatch_leases(job_id char(32),version int,owner_token char(32),lease_until datetime(6),primary key(job_id,version));
CREATE TABLE IF NOT EXISTS handoff_claims(handoff_id char(32) primary key,expires_at datetime(6));
CREATE TABLE IF NOT EXISTS dead_jobs(job_id char(32) primary key,reason varchar(64),attempt int,sent boolean default false);
CREATE TABLE IF NOT EXISTS audit_log(id bigint auto_increment primary key,actor varchar(64),action varchar(64),object_id varchar(64),created_at datetime(6) default current_timestamp(6));
CREATE TABLE IF NOT EXISTS handoff_context(handoff_id char(32) primary key,trigger_message_id char(32),source varchar(16),attempts int,summary json);
CREATE TABLE IF NOT EXISTS job_schedule(job_id char(32) primary key,next_run_at datetime(6));
CREATE TABLE IF NOT EXISTS export_files(id char(32) primary key,body mediumtext,expires_at datetime);
CREATE TABLE IF NOT EXISTS export_jobs(id char(32) primary key,actor varchar(64) not null,created_at datetime not null default current_timestamp);
CREATE TABLE IF NOT EXISTS knowledge_documents(id char(32) primary key,title varchar(200),subject_id varchar(64),status varchar(24),mode varchar(12),job_id char(32) unique);
INSERT IGNORE INTO users(id,role,display_name) VALUES ('student','student','演示学生'),('student2','student','演示学生乙'),('teacher','teacher','演示教师'),('admin','admin','演示管理员');
INSERT IGNORE INTO subjects(id,code,name) VALUES ('math','math','数学');
INSERT IGNORE INTO subjects(id,code,name) VALUES ('chinese','chinese','语文'),('english','english','英语');
INSERT IGNORE INTO users(id,role,display_name) VALUES ('teacher2','teacher','演示教师乙');
INSERT IGNORE INTO knowledge_documents(id,title,subject_id,status,mode,job_id) VALUES ('demo-math-discriminant','示例资料','math','published','mock','demo-math-seed');
INSERT IGNORE INTO teacher_subjects SELECT u.id,s.id FROM users u JOIN subjects s ON (u.id='teacher' AND s.id IN ('math','chinese','english')) OR (u.id='teacher2' AND s.id='math') WHERE NOT EXISTS (SELECT 1 FROM teacher_subjects t WHERE t.teacher_id=u.id);

CREATE TABLE IF NOT EXISTS kb_books(id char(32) primary key,subject_id varchar(64) not null,latest char(32),active char(32),revision bigint not null default 0);
CREATE TABLE IF NOT EXISTS knowledge_ingest_jobs(id char(32) primary key,document_id char(32) not null,title varchar(200) not null,grade varchar(64),edition varchar(100),suffix varchar(8),file_hash char(64),index_build_id char(64),parser varchar(64),status varchar(24),progress int default 0,last_error_code varchar(64),token char(32),lease_until datetime(6),attempt int default 0,created_at datetime(6) default current_timestamp(6),index(document_id),index(status,lease_until));
CREATE TABLE IF NOT EXISTS kb_originals(job_id char(32) primary key,body longblob not null);
CREATE TABLE IF NOT EXISTS kb_outbox(job_id char(32) primary key,epoch int default 1,available_at datetime(6) default current_timestamp(6));
CREATE TABLE IF NOT EXISTS kb_chunks(chunk_id char(64) primary key,job_id char(32),ordinal int,chapter varchar(255),page int,end_page int,first_block int,last_block int,content_hash char(64),body mediumtext,unique(job_id,ordinal));
CREATE TABLE IF NOT EXISTS kb_publications(document_id char(32),revision bigint,job_id char(32),actor varchar(64),action varchar(20),created_at datetime(6) default current_timestamp(6),primary key(document_id,revision));

CREATE TABLE IF NOT EXISTS user_profiles(user_id varchar(64) primary key,kind varchar(16),school_number varchar(64),class_name varchar(80),unique(kind,school_number));
CREATE TABLE IF NOT EXISTS registration_requests(id char(32) primary key,user_id varchar(64) unique,decision varchar(16) default 'pending',reason varchar(300),reviewer varchar(64),created_at datetime(6) default current_timestamp(6),reviewed_at datetime(6));
CREATE TABLE IF NOT EXISTS invitation_codes(id char(32) primary key,code_hash char(64) unique,quota int,used int default 0,expires_at datetime,revoked boolean default false,issuer varchar(64),created_at datetime(6) default current_timestamp(6));

CREATE TABLE IF NOT EXISTS user_operation_logs(id bigint auto_increment primary key,actor varchar(64),action varchar(32),target varchar(64),created_at datetime(6) default current_timestamp(6));

CREATE TABLE IF NOT EXISTS agent_execution_logs(
 id BIGINT PRIMARY KEY AUTO_INCREMENT, generation_id CHAR(32) NOT NULL,
 session_id CHAR(32) NOT NULL, node_name VARCHAR(64) NOT NULL, attempt INT NOT NULL,
 status VARCHAR(32) NOT NULL, reason_code VARCHAR(64), duration_ms INT NOT NULL,
 details JSON, created_at DATETIME(6) DEFAULT CURRENT_TIMESTAMP(6),
 INDEX idx_generation(generation_id,id), INDEX idx_session(session_id,id)
);
