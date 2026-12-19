import os
import sqlite3
import json
from flask import Flask, request, redirect, url_for, render_template_string
from openai import OpenAI

app = Flask(__name__)

client = OpenAI(
    api_key=os.environ.get("DEEPSEEK_API_KEY"),
    base_url="https://api.deepseek.com"
)

COMMON_STYLE = '''
<style>
*{box-sizing:border-box;font-family:system-ui,sans-serif;margin:0;padding:0}
body{background:#f3f5f8;padding:24px;max-width:1100px;margin:0 auto}
nav{margin-bottom:20px;background:#fff;padding:12px;border-radius:8px;box-shadow:0 2px 6px #00000015}
nav a{margin:0 10px;text-decoration:none;color:#2563eb;font-weight:bold}
.box{background:#fff;padding:20px;border-radius:10px;box-shadow:0 2px 8px #00000012;margin-bottom:18px}
input,textarea,button,select{padding:8px 10px;margin:6px 0;border:1px solid #ccc;border-radius:6px;font-size:14px}
button{background:#2563eb;color:#fff;border:none;cursor:pointer}
.btn-ok{background:#22c55e}
.btn-no{background:#ef4444}
.pass-text{color:#16a34a;font-weight:bold}
table{width:100%;border-collapse:collapse;margin-top:10px}
th,td{border:1px solid #ddd;padding:9px;text-align:center}
th{background:#eff6ff}
.err{color:red}
</style>
'''
NAV_HTML = '''
<nav>
    <a href="/member">成员管理</a>
    <a href="/schedule">值日排班</a>
    <a href="/agreement">寝室公约</a>
</nav>
'''

def init_db():
    conn = sqlite3.connect("dorm.db")
    cur = conn.cursor()
    # 成员表
    cur.execute('''CREATE TABLE IF NOT EXISTS member (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        name TEXT NOT NULL,
        available_week TEXT,
        hate_task TEXT,
        remark TEXT
    )''')
    # 公约表
    cur.execute('''CREATE TABLE IF NOT EXISTS pact (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        content TEXT NOT NULL,
        agree INTEGER DEFAULT 0,
        disagree INTEGER DEFAULT 0,
        status TEXT DEFAULT 'draft'
    )''')
    conn.commit()
    conn.close()

init_db()

# ========== 成员管理 ==========
@app.route("/member", methods=["GET","POST"])
def member_page():
    conn = sqlite3.connect("dorm.db")
    cur = conn.cursor()
    edit_data = None
    if request.method == "POST":
        action = request.form.get("action","add")
        if action == "add":
            name = request.form["name"]
            avail = request.form["available_week"]
            hate = request.form["hate_task"]
            remark = request.form["remark"]
            cur.execute("INSERT INTO member(name,available_week,hate_task,remark) VALUES (?,?,?,?)",
                        (name,avail,hate,remark))
        elif action == "edit_save":
            mid = request.form["id"]
            name = request.form["name"]
            avail = request.form["available_week"]
            hate = request.form["hate_task"]
            remark = request.form["remark"]
            cur.execute("UPDATE member SET name=?,available_week=?,hate_task=?,remark=? WHERE id=?",
                        (name,avail,hate,remark,mid))
        elif action == "delete":
            mid = request.form["id"]
            cur.execute("DELETE FROM member WHERE id=?",(mid,))
        elif action == "edit":
            mid = request.form["id"]
            row = cur.execute("SELECT * FROM member WHERE id=?",(mid,)).fetchone()
            if row:
                edit_data = row
        conn.commit()
    members = cur.execute("SELECT * FROM member").fetchall()
    conn.close()

    fill_name = fill_avail = fill_hate = fill_remark = ""
    if edit_data:
        fill_name, fill_avail, fill_hate, fill_remark = edit_data[1], edit_data[2], edit_data[3], edit_data[4]

    table_rows = ""
    for m in members:
        table_rows += f'''
        <tr>
            <td>{m[0]}</td>
            <td>{m[1]}</td>
            <td>{m[2]}</td>
            <td>{m[3]}</td>
            <td>{m[4]}</td>
            <td>
                <form method="post" style="display:inline">
                    <input type="hidden" name="action" value="edit">
                    <input type="hidden" name="id" value="{m[0]}">
                    <button type="submit">编辑</button>
                </form>
                <form method="post" style="display:inline" onsubmit="return confirm('确定删除？')">
                    <input type="hidden" name="action" value="delete">
                    <input type="hidden" name="id" value="{m[0]}">
                    <button type="submit">删除</button>
                </form>
            </td>
        </tr>
        '''
    page_html = COMMON_STYLE + NAV_HTML + f'''
    <div class="box">
        <h2>添加/编辑寝室成员</h2>
        <form method="post">
            <input type="hidden" name="action" value="add">
            <input type="hidden" name="id" value="">
            <input name="name" placeholder="姓名" value="{fill_name}" required><br>
            <input name="available_week" placeholder="可值日星期，逗号分隔" value="{fill_avail}"><br>
            <input name="hate_task" placeholder="不愿做任务，逗号分隔" value="{fill_hate}"><br>
            <textarea name="remark" placeholder="备注">{fill_remark}</textarea><br>
            <button type="submit">保存成员</button>
        </form>
    </div>
    <div class="box">
        <h2>成员列表</h2>
        <table>
            <tr><th>ID</th><th>姓名</th><th>可值日时间</th><th>不想做的任务</th><th>备注</th><th>操作</th></tr>
            {table_rows}
        </table>
    </div>
    '''
    return render_template_string(page_html)

# ========== 值日排班 ==========
def ai_parse_constraint(text:str):
    sys_prompt = '''
你是约束提取器。用户输入一段描述寝室值日约束的自然语言。
输出严格JSON，不要别的文字。结构：
{
  "banned_days": {"姓名":["周一","周二"]},
  "hate_task": {"姓名":["倒垃圾","拖地"]}
}
如果没有对应约束，对应数组为空。只识别人名、不能值日星期、排斥任务。
星期只保留：周一、周二、周三、周四、周五。任务只识别：倒垃圾、拖地、擦桌子。
'''
    resp = client.chat.completions.create(
        model="deepseek-chat",
        messages=[
            {"role":"system","content":sys_prompt},
            {"role":"user","content":text}
        ],
        temperature=0
    )
    raw = resp.choices[0].message.content
    return json.loads(raw)

def schedule_algorithm(members, ai_constraint):
    weekdays = ["周一","周二","周三","周四","周五"]
    task_pool = ["倒垃圾","拖地","擦桌子"]
    banned_days = ai_constraint.get("banned_days",{})
    hate_task_ai = ai_constraint.get("hate_task",{})

    hate = {}
    for m in members:
        name = m[1]
        db_h = [x.strip() for x in m[3].split(",") if x.strip()] if m[3] else []
        ai_h = hate_task_ai.get(name, [])
        hate[name] = list(set(db_h + ai_h))

    allow_day = {}
    for m in members:
        name = m[1]
        db_avail = [x.strip() for x in m[2].split(",") if x.strip()] if m[2] else weekdays
        ban = banned_days.get(name, [])
        allow_day[name] = [d for d in db_avail if d not in ban and d in weekdays]

    count = {m[1]:0 for m in members}
    day_assign = {}

    for d in weekdays:
        candidates = [m for m in members if d in allow_day[m[1]]]
        candidates.sort(key=lambda x: count[x[1]])
        selected = candidates[:2]
        if len(selected) < 2:
            selected = candidates
        assigned = []
        for person in selected:
            name = person[1]
            suitable = [t for t in task_pool if t not in hate[name]]
            assign_task = suitable[0] if suitable else task_pool[0]
            assigned.append({"name":name, "task":assign_task})
            count[name] += 1
        day_assign[d] = assigned
    return day_assign, count

@app.route("/schedule", methods=["GET","POST"])
def schedule_page():
    conn = sqlite3.connect("dorm.db")
    cur = conn.cursor()
    members = cur.execute("SELECT id,name,available_week,hate_task,remark FROM member").fetchall()
    conn.close()
    error = ""
    schedule_result = None
    stat_result = None
    user_text = ""
    if request.method == "POST":
        user_text = request.form.get("text","")
        try:
            cons = ai_parse_constraint(user_text)
            schedule_result, stat_result = schedule_algorithm(members, cons)
        except Exception as e:
            error = f"解析/排班出错：{e}"
    table_schedule = ""
    if schedule_result:
        for day, people in schedule_result.items():
            people_txt = "；".join(f"{p['name']}：{p['task']}" for p in people)
            table_schedule += f"<tr><td>{day}</td><td>{people_txt}</td></tr>"
    stat_html = ""
    if stat_result:
        stat_html = "<h3>每个人值日次数统计</h3><ul>"
        for name, c in stat_result.items():
            stat_html += f"<li>{name}：{c} 次</li>"
        stat_html += "</ul>"
    page_html = COMMON_STYLE + NAV_HTML + f'''
    <div class="box">
        <h2>智能值日排班</h2>
        <form method="post">
            <p>输入约束（大白话）：</p>
            <textarea name="text" style="width:100%;height:90px" placeholder="例如：周伯通周三有课别排他，洪七公不倒垃圾但可以拖地">{user_text}</textarea><br>
            <button type="submit">AI解析约束并排班</button>
        </form>
        <div class="err">{error}</div>
    </div>
    <div class="box">
        <h3>排班结果</h3>
        <table>
            <tr><th>星期</th><th>值日人员 & 任务</th></tr>
            {table_schedule}
        </table>
        {stat_html}
    </div>
    '''
    return render_template_string(page_html)

# ========== 寝室公约协商（新增） ==========
def ai_gen_pact(desc):
    prompt = f'''
根据用户描述的寝室情况，生成5~7条寝室公约。
要求：每条非常具体，禁止空话，每条文字不超过30个字。
只输出json数组，数组里面是公约文本，不要额外文字。
例子：["晚上23:30后打游戏必须佩戴耳机","零食垃圾当天及时清理"]
用户描述：{desc}
'''
    resp = client.chat.completions.create(
        model="deepseek-chat",
        messages=[
            {"role":"user","content":prompt}
        ],
        temperature=0.4
    )
    raw = resp.choices[0].message.content
    return json.loads(raw)

@app.route("/agreement", methods=["GET","POST"])
def agreement_page():
    conn = sqlite3.connect("dorm.db")
    cur = conn.cursor()
    error = ""
    export_text = ""
    action = request.form.get("act","")

    if action == "gen":
        desc = request.form.get("desc","").strip()
        if desc:
            try:
                list_rule = ai_gen_pact(desc)
                for line in list_rule:
                    cur.execute("INSERT INTO pact(content,agree,disagree,status) VALUES (?,0,0,'draft')",(line,))
                conn.commit()
            except Exception as e:
                error = "AI生成公约失败：" + str(e)
    elif action == "vote_agree":
        pid = int(request.form["pid"])
        cur.execute("UPDATE pact SET agree = agree + 1 WHERE id = ?",(pid,))
        cur.execute("SELECT agree FROM pact WHERE id = ?",(pid,))
        cnt = cur.fetchone()[0]
        if cnt >= 4:
            cur.execute("UPDATE pact SET status = 'pass' WHERE id = ?",(pid,))
        conn.commit()
    elif action == "vote_disagree":
        pid = int(request.form["pid"])
        cur.execute("UPDATE pact SET disagree = disagree + 1 WHERE id = ?",(pid,))
        conn.commit()
    elif action == "export":
        passed = cur.execute("SELECT content FROM pact WHERE status='pass'").fetchall()
        export_text = "\n".join(r[0] for r in passed)

    all_pact = cur.execute("SELECT id,content,agree,disagree,status FROM pact").fetchall()
    conn.close()

    passed_html = ""
    draft_html = ""
    for p in all_pact:
        pid,content,agree,disagree,status = p
        if status == "pass":
            passed_html += f'''
            <div style="margin:8px 0;">
                <span class="pass-text">{content} 【已通过】 赞成:{agree} 反对:{disagree}</span>
            </div>
            '''
        else:
            draft_html += f'''
            <div style="margin:8px 0;">
                {content} &nbsp;&nbsp;赞成:{agree} 反对:{disagree}
                <form method="post" style="display:inline">
                    <input type="hidden" name="act" value="vote_agree">
                    <input type="hidden" name="pid" value="{pid}">
                    <button type="submit" class="btn-ok">赞成</button>
                </form>
                <form method="post" style="display:inline">
                    <input type="hidden" name="act" value="vote_disagree">
                    <input type="hidden" name="pid" value="{pid}">
                    <button type="submit" class="btn-no">反对</button>
                </form>
            </div>
            '''
    page_html = COMMON_STYLE + NAV_HTML + f'''
    <div class="box">
        <h2>寝室公约协商</h2>
        <form method="post">
            <p>描述寝室现状：</p>
            <textarea name="desc" style="width:100%;height:100px" placeholder="例如：周伯通经常熬夜打游戏，洪七公爱吃零食不收拾"></textarea><br>
            <button type="submit" name="act" value="gen">AI生成公约条款</button>
        </form>
        <div class="err">{error}</div>
    </div>

    <div class="box">
        <h3 style="color:#16a34a">✅ 已通过公约</h3>
        {passed_html if passed_html else "<p>暂无已通过公约</p>"}
    </div>

    <div class="box">
        <h3>📝 草案公约（投票中）</h3>
        {draft_html if draft_html else "<p>暂无草案，请先生成公约</p>"}
    </div>

    <div class="box">
        <form method="post">
            <button type="submit" name="act" value="export">结束协商，导出最终公约</button>
        </form>
        {f'<textarea readonly style="width:100%;height:120px;margin-top:10px;">{export_text}</textarea>' if export_text else ""}
    </div>
    '''
    return render_template_string(page_html)

@app.route("/")
def index():
    return redirect(url_for("member_page"))

if __name__ == "__main__":
    app.run(debug=True)
