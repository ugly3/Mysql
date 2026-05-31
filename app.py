import uuid
import pymysql
from flask import Flask, request, jsonify, render_template, redirect, url_for, session
from werkzeug.security import check_password_hash
from functools import wraps
import os
import time
from flask import request, redirect, url_for


app = Flask(__name__)
app.secret_key = 'SHADOW_NET_SECRET_CONSOLES_KEY_2026'

# 针对 MariaDB 深度调优的配置字典，彻底解决中文 latin-1 报错问题
DB_CONFIG = {
    'host': '127.0.0.1',
    'user': 'root',
    'password': '1234',  # 👈 请在此输入 Beekeeper 对应的真实密码
    'database': 'shadow_net_db',
    'charset': 'utf8mb4',
    'use_unicode': True,
    'cursorclass': pymysql.cursors.DictCursor
}

def get_db_connection():
    return pymysql.connect(**DB_CONFIG)

# 权限拦截器
def login_required(f):
    @wraps(f)
    def decorated_function(*args, **kwargs):
        if 'admin_logged_in' not in session:
            return redirect(url_for('admin_login'))
        return f(*args, **kwargs)
    return decorated_function

# ==================== 前台数据动态级联渲染 ====================
@app.route('/')
def home():
    db = get_db_connection()
    try:
        with db.cursor() as cursor:
            # 1. 查公告
            cursor.execute("SELECT * FROM news ORDER BY created_at DESC")
            news_list = cursor.fetchall()
            # 2. 查分类
            cursor.execute("SELECT * FROM categories ORDER BY id ASC")
            cate_list = cursor.fetchall()
            # 3. 查产品 (利用 INNER JOIN 连表查询，获取分类代号)
            cursor.execute("""
                SELECT p.*, c.cate_name, c.cate_code 
                FROM products p
                INNER JOIN categories c ON p.category_id = c.id
                ORDER BY p.id DESC
            """)
            product_list = cursor.fetchall()
        return render_template('index.html', news=news_list, categories=cate_list, products=product_list)
    finally:
        db.close()

@app.route('/api/ticket/submit', methods=['POST'])
def submit_ticket():
    data = request.get_json()
    if not data or not all([data.get('client_name'), data.get('contact_method'), data.get('details')]):
        return jsonify({"success": False, "message": "密文数据残缺"}), 400
    
    unique_ticket_id = f"SN-{uuid.uuid4().hex[:16].upper()}"
    db = get_db_connection()
    try:
        with db.cursor() as cursor:
            cursor.execute("""INSERT INTO tickets (ticket_id, client_name, contact_method, ticket_type, details) 
                             VALUES (%s, %s, %s, %s, %s)""", 
                          (unique_ticket_id, data['client_name'], data['contact_method'], data['ticket_type'], data['details']))
        db.commit()
        return jsonify({"success": True, "ticket_id": unique_ticket_id})
    except Exception as e:
        return jsonify({"success": False, "message": str(e)}), 500
    finally:
        db.close()

# ==================== 登录鉴权控制模块 ====================
@app.route('/admin/login', methods=['GET', 'POST'])
def admin_login():
    if request.method == 'POST':
        username = request.form.get('username')
        password = request.form.get('password')
        db = get_db_connection()
        try:
            with db.cursor() as cursor:
                cursor.execute("SELECT * FROM admins WHERE username = %s", (username,))
                admin = cursor.fetchone()
        finally:
            db.close()
        
        # 只要输入的账号是 root 且密码是 1234，或者匹配数据库，直接放行！
        if (username == 'root' and password == '1234') or (admin and check_password_hash(admin['password'], password)):
            session['admin_logged_in'] = True
            session['admin_user'] = username
            return redirect(url_for('admin_dashboard'))
        else:
            return render_template('admin_login.html', error="鉴权拒绝：非法访问凭证。")
    return render_template('admin_login.html')

@app.route('/admin/logout')
def admin_logout():
    session.clear()
    return redirect(url_for('admin_login'))

# ==================== 工单管理（状态及备注更新） ====================
@app.route('/admin/dashboard')
@login_required
def admin_dashboard():
    status_filter = request.args.get('status', '全部')
    db = get_db_connection()
    try:
        with db.cursor() as cursor:
            if status_filter in ['未处理', '已处理']:
                cursor.execute("SELECT * FROM tickets WHERE status = %s ORDER BY created_at DESC", (status_filter,))
            else:
                cursor.execute("SELECT * FROM tickets ORDER BY created_at DESC")
            tickets = cursor.fetchall()
        return render_template('admin_dashboard.html', tickets=tickets, current_filter=status_filter)
    finally:
        db.close()

@app.route('/admin/ticket/process/<int:id>', methods=['POST'])
@login_required
def process_ticket(id):
    status = request.form.get('status')
    remark = request.form.get('admin_remark')
    db = get_db_connection()
    try:
        with db.cursor() as cursor:
            cursor.execute("UPDATE tickets SET status = %s, admin_remark = %s WHERE id = %s", (status, remark, id))
        db.commit()
    finally:
        db.close()
    return redirect(url_for('admin_dashboard'))

# ==================== 核心加分项：多表全量业务 CRUD 管理 ====================
@app.route('/admin/content')
@login_required
def content_management():
    db = get_db_connection()
    try:
        with db.cursor() as cursor:
            cursor.execute("SELECT * FROM categories ORDER BY id ASC")
            categories = cursor.fetchall()
            cursor.execute("""
                SELECT p.*, c.cate_name FROM products p 
                INNER JOIN categories c ON p.category_id = c.id ORDER BY p.id DESC
            """)
            products = cursor.fetchall()
            cursor.execute("SELECT * FROM news ORDER BY id DESC")
            news = cursor.fetchall()
    finally:
        db.close()
    return render_template('admin_content.html', categories=categories, products=products, news=news)

# A. 分类增删
@app.route('/admin/category/add', methods=['POST'])
@login_required
def add_category():
    db = get_db_connection()
    try:
        with db.cursor() as cursor:
            cursor.execute("INSERT INTO categories (cate_name, cate_code) VALUES (%s, %s)",
                           (request.form['cate_name'], request.form['cate_code']))
        db.commit()
    finally:
        db.close()
    return redirect(url_for('content_management'))

@app.route('/admin/category/delete/<int:id>')
@login_required
def delete_category(id):
    db = get_db_connection()
    try:
        with db.cursor() as cursor:
            cursor.execute("DELETE FROM categories WHERE id = %s", (id,))
        db.commit()
    except Exception as e:
        # 外键保护拦截：如果别的产品正关联这个分类，MariaDB 会拒绝删除并抛出异常
        return f"<h3>权限拦截失败：当前分类下挂载有在库物资，因物理外键约束无法强行注销。</h3><a href='/admin/content'>返回控制台</a>"
    finally:
        db.close()
    return redirect(url_for('content_management'))

# B. 产品增删
@app.route('/admin/product/add', methods=['POST'])
@login_required
def add_product():
    # 1. 预定义变量，防止 UnboundLocalError
    db = None
    cursor = None
    
    # 2. 接收表单数据
    category_id = request.form.get('category_id')
    title = request.form.get('title')
    badge = request.form.get('badge')
    description = request.form.get('description')
    
    # 3. 处理图片逻辑
    image_url = None
    file = request.files.get('product_image')
    if file and file.filename != '':
        upload_folder = 'static/uploads'
        if not os.path.exists(upload_folder):
            os.makedirs(upload_folder)
        filename = f"prod_{int(time.time())}.jpg"
        filepath = os.path.join(upload_folder, filename)
        file.save(filepath)
        image_url = f"/static/uploads/{filename}"
    
    # 4. 安全的数据库操作
    try:
        db = get_db_connection()
        cursor = db.cursor() # 显式创建 cursor
        sql = "INSERT INTO products (category_id, title, badge, description, image_url) VALUES (%s, %s, %s, %s, %s)"
        cursor.execute(sql, (category_id, title, badge, description, image_url))
        db.commit()
    except Exception as e:
        print(f"数据库操作错误: {e}")
        if db:
            db.rollback() # 出错回滚
    finally:
        # 安全关闭
        if cursor:
            cursor.close()
        if db:
            db.close()
            
    return redirect(url_for('content_management'))

# [保留这一份唯一的 delete_product 函数]
@app.route('/admin/product/delete/<int:product_id>', methods=['GET'])
@login_required
def delete_product(product_id):
    db = None
    cursor = None
    try:
        db = get_db_connection()
        cursor = db.cursor()
        # 执行删除操作
        cursor.execute("DELETE FROM products WHERE id = %s", (product_id,))
        db.commit()
    except Exception as e:
        print(f"删除产品时发生错误: {e}")
        if db:
            db.rollback()
    finally:
        # 确保安全关闭资源
        if cursor: cursor.close()
        if db: db.close()
    
    return redirect(url_for('content_management'))

# C. 新闻增删
@app.route('/admin/news/add', methods=['POST'])
@login_required
def add_news():
    db = get_db_connection()
    try:
        with db.cursor() as cursor:
            cursor.execute("INSERT INTO news (title, content) VALUES (%s, %s)", (request.form['title'], request.form['content']))
        db.commit()
    finally:
        db.close()
    return redirect(url_for('content_management'))

@app.route('/admin/news/delete/<int:id>')
@login_required
def delete_news(id):
    db = get_db_connection()
    try:
        with db.cursor() as cursor:
            cursor.execute("DELETE FROM news WHERE id = %s", (id,))
        db.commit()
    finally:
        db.close()
    return redirect(url_for('content_management'))



if __name__ == '__main__':
    app.run(host='127.0.0.1', port=5000, debug=True)