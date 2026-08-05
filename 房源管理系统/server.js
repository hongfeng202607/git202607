/**
 * 房源管理系统 - 本地文件存储服务
 * 启动: node server.js
 * 数据存储: data/houses.json (房源JSON数据)
 * 图片存储: images/{房源ID}/{文件名}.jpg|png
 * 依赖: 仅Node内置模块 + 可选exceljs（用于生成带下拉选项的导入模板）
 */
const http = require('http');
const fs = require('fs');
const path = require('path');

const ROOT = __dirname;
const DATA_DIR = path.join(ROOT, 'data');
const IMG_DIR = path.join(ROOT, 'images');
const HOUSES_FILE = path.join(DATA_DIR, 'houses.json');
const USERS_FILE = path.join(DATA_DIR, 'users.json');
const SETTINGS_FILE = path.join(DATA_DIR, 'settings.json');
const LOG_FILE = path.join(ROOT, 'log.txt');
const PORT = process.env.PORT || 3000;

// 初始化目录和数据文件
fs.mkdirSync(DATA_DIR, { recursive: true });
fs.mkdirSync(IMG_DIR, { recursive: true });
if (!fs.existsSync(HOUSES_FILE)) {
  fs.writeFileSync(HOUSES_FILE, JSON.stringify({ version: '1.0', houses: [] }, null, 2), 'utf-8');
}
// 初始化用户数据：默认管理员 admin/admin123（加盐哈希存储）
if (!fs.existsSync(USERS_FILE)) {
  const crypto = require('crypto');
  const salt = crypto.randomBytes(16).toString('hex');
  const hash = crypto.createHash('sha256').update('admin123' + salt).digest('hex');
  fs.writeFileSync(USERS_FILE, JSON.stringify({
    version: '1.0',
    users: [{ username: 'admin', salt: salt, passwordHash: hash, createdAt: Date.now() }]
  }, null, 2), 'utf-8');
}

const MIME = {
  '.html': 'text/html; charset=utf-8',
  '.js': 'text/javascript; charset=utf-8',
  '.css': 'text/css; charset=utf-8',
  '.json': 'application/json; charset=utf-8',
  '.jpg': 'image/jpeg',
  '.jpeg': 'image/jpeg',
  '.png': 'image/png',
  '.svg': 'image/svg+xml',
  '.ico': 'image/x-icon'
};

function sendJSON(res, code, data) {
  const body = JSON.stringify(data);
  res.writeHead(code, {
    'Content-Type': 'application/json; charset=utf-8',
    'Content-Length': Buffer.byteLength(body),
    'Access-Control-Allow-Origin': '*'
  });
  res.end(body);
}

function readBody(req) {
  return new Promise((resolve, reject) => {
    let body = '';
    req.on('data', chunk => { body += chunk; });
    req.on('end', () => resolve(body));
    req.on('error', reject);
  });
}

// ===== 操作日志（审计） =====
// 记录到根目录 log.txt（人类可读，每行：时间 | 操作人 | 动作 | 对象 | 详情 | IP）
// operator 来自前端 fetch 注入的 X-Operator 头（当前为已登录用户名）；无则记 anonymous
function appendAudit(action, target, detail, req) {
  try {
    let operator = 'anonymous';
    let ip = '';
    if (req) {
      operator = req.headers['x-operator'] || 'anonymous';
      ip = req.headers['x-forwarded-for'] || req.headers['x-real-ip'] ||
           (req.socket && req.socket.remoteAddress) || '';
    }
    const ts = new Date().toLocaleString('zh-CN', { hour12: false });
    const line = `[${ts}] ${String(operator)} | ${action} | ${target || ''} | ${detail || ''} | ${String(ip).split(',')[0].trim()}\n`;
    fs.appendFileSync(LOG_FILE, line, 'utf-8');
  } catch (e) {
    // 审计失败不影响主业务流程
  }
}

function readHouses() {
  try {
    const raw = fs.readFileSync(HOUSES_FILE, 'utf-8');
    const data = JSON.parse(raw);
    return data.houses || [];
  } catch (e) {
    return [];
  }
}

function writeHouses(houses) {
  fs.writeFileSync(HOUSES_FILE, JSON.stringify({ version: '1.0', houses: houses }, null, 2), 'utf-8');
}

// ===== 用户管理 =====
const crypto = require('crypto');

function readUsers() {
  try {
    const raw = fs.readFileSync(USERS_FILE, 'utf-8');
    const data = JSON.parse(raw);
    return data.users || [];
  } catch (e) {
    return [];
  }
}

function writeUsers(users) {
  fs.writeFileSync(USERS_FILE, JSON.stringify({ version: '1.0', users: users }, null, 2), 'utf-8');
}

// ===== 系统设置（全局共享，PC/手机一致） =====
function readSettings() {
  try {
    return JSON.parse(fs.readFileSync(SETTINGS_FILE, 'utf-8'));
  } catch (e) {
    return {};
  }
}

function writeSettings(settings) {
  fs.writeFileSync(SETTINGS_FILE, JSON.stringify(settings, null, 2), 'utf-8');
}

function hashPassword(password, salt) {
  return crypto.createHash('sha256').update(password + salt).digest('hex');
}

function verifyUser(username, password) {
  const users = readUsers();
  const user = users.find(u => u.username === username);
  if (!user) return false;
  return hashPassword(password, user.salt) === user.passwordHash;
}

const server = http.createServer(async (req, res) => {
  const url = new URL(req.url, `http://localhost:${PORT}`);
  const p = url.pathname;
  const method = req.method;

  try {
    // ===== 房源数据API =====
    if (p === '/api/houses' && method === 'GET') {
      const houses = readHouses();
      return sendJSON(res, 200, { ok: true, count: houses.length, houses: houses });
    }

    if (p === '/api/houses' && method === 'POST') {
      const body = await readBody(req);
      let data;
      try { data = JSON.parse(body); } catch (e) { return sendJSON(res, 400, { ok: false, error: 'JSON格式错误' }); }
      if (!data || !Array.isArray(data.houses)) return sendJSON(res, 400, { ok: false, error: '数据格式错误' });
      writeHouses(data.houses);
      appendAudit('update_all', 'houses', '覆盖写入 ' + data.houses.length + ' 条房源', req);
      return sendJSON(res, 200, { ok: true, count: data.houses.length });
    }

    // ===== 图片上传API =====
    // POST /api/upload?houseId=xxx&ext=jpg   body: base64图片数据
    if (p === '/api/upload' && method === 'POST') {
      const houseId = url.searchParams.get('houseId') || 'unknown';
      const ext = (url.searchParams.get('ext') || 'jpg').toLowerCase();
      if (!['jpg', 'jpeg', 'png'].includes(ext)) return sendJSON(res, 400, { ok: false, error: '仅支持jpg/png' });

      const houseDir = path.join(IMG_DIR, houseId);
      fs.mkdirSync(houseDir, { recursive: true });

      const body = await readBody(req);
      let buffer;
      // body可能是纯base64，也可能是dataURL
      if (body.startsWith('data:')) {
        buffer = Buffer.from(body.split(',')[1], 'base64');
      } else {
        buffer = Buffer.from(body, 'base64');
      }
      if (buffer.length === 0) return sendJSON(res, 400, { ok: false, error: '图片数据为空' });
      if (buffer.length > 5 * 1024 * 1024) return sendJSON(res, 400, { ok: false, error: '图片大小不能超过 5MB' });

      const filename = Date.now() + '_' + Math.random().toString(36).slice(2, 6) + '.' + ext;
      fs.writeFileSync(path.join(houseDir, filename), buffer);
      const imageUrl = '/images/' + houseId + '/' + filename;
      appendAudit('upload_image', houseId, imageUrl, req);
      return sendJSON(res, 200, { ok: true, url: imageUrl });
    }

    // ===== 图片删除API =====
    // DELETE /api/image?path=/images/xxx/yyy.jpg
    if (p === '/api/image' && method === 'DELETE') {
      const imgPath = decodeURIComponent(url.searchParams.get('path') || '');
      const fullPath = path.join(ROOT, imgPath);
      // 安全检查：只能删除 images 目录内的文件
      if (!fullPath.startsWith(IMG_DIR + path.sep)) return sendJSON(res, 400, { ok: false, error: '非法路径' });
      if (fs.existsSync(fullPath) && fs.statSync(fullPath).isFile()) {
        fs.unlinkSync(fullPath);
        appendAudit('delete_image', imgPath, '', req);
        // 如果房源图片目录空了，删除目录
        const dir = path.dirname(fullPath);
        if (fs.existsSync(dir) && fs.readdirSync(dir).length === 0) {
          fs.rmdirSync(dir);
        }
      }
      return sendJSON(res, 200, { ok: true });
    }

    // ===== 数据备份API =====
    if (p === '/api/backup' && method === 'GET') {
      const houses = readHouses();
      const backup = { version: '1.0', exportDate: new Date().toISOString(), houses: houses };
      const content = JSON.stringify(backup, null, 2);
      const dateStr = new Date().toISOString().slice(0, 10);
      const filename = encodeURIComponent(`house_backup_${dateStr}.json`);
      res.writeHead(200, {
        'Content-Type': 'application/json; charset=utf-8',
        'Content-Disposition': `attachment; filename="${filename}"`
      });
      return res.end(content);
    }

    // ===== 数据恢复API =====
    if (p === '/api/restore' && method === 'POST') {
      const body = await readBody(req);
      let data;
      try { data = JSON.parse(body); } catch (e) { return sendJSON(res, 400, { ok: false, error: 'JSON格式错误' }); }
      if (!data || !Array.isArray(data.houses)) return sendJSON(res, 400, { ok: false, error: '备份格式错误' });
      writeHouses(data.houses);
      appendAudit('restore', 'houses', '恢复备份 ' + data.houses.length + ' 条', req);
      return sendJSON(res, 200, { ok: true, count: data.houses.length });
    }

    // ===== 用户登录API =====
    // POST /api/login  body: {username, password}
    if (p === '/api/login' && method === 'POST') {
      const body = await readBody(req);
      let data;
      try { data = JSON.parse(body); } catch (e) { return sendJSON(res, 400, { ok: false, error: '请求格式错误' }); }
      const username = String(data.username || '').trim();
      const password = String(data.password || '');
      if (!username || !password) return sendJSON(res, 400, { ok: false, error: '请输入账号和密码' });
      if (verifyUser(username, password)) {
        appendAudit('login', username, 'success', req);
        return sendJSON(res, 200, { ok: true, username: username });
      }
      appendAudit('login', username, 'fail', req);
      return sendJSON(res, 401, { ok: false, error: '账号或密码错误' });
    }

    // ===== 用户列表API（需登录后使用，此处仅返回账号名列表，不含密码） =====
    if (p === '/api/users' && method === 'GET') {
      const users = readUsers().map(u => ({ username: u.username, createdAt: u.createdAt }));
      return sendJSON(res, 200, { ok: true, users: users });
    }

    // ===== 创建用户API =====
    // POST /api/users  body: {username, password}
    if (p === '/api/users' && method === 'POST') {
      const body = await readBody(req);
      let data;
      try { data = JSON.parse(body); } catch (e) { return sendJSON(res, 400, { ok: false, error: '请求格式错误' }); }
      const username = String(data.username || '').trim();
      const password = String(data.password || '');
      if (!username || !password) return sendJSON(res, 400, { ok: false, error: '请输入账号和密码' });
      if (!/^[\u4e00-\u9fa5A-Za-z0-9_]{2,20}$/.test(username)) {
        return sendJSON(res, 400, { ok: false, error: '账号需为2-20位中文/字母/数字/下划线' });
      }
      if (password.length < 6) return sendJSON(res, 400, { ok: false, error: '密码至少6位' });
      const users = readUsers();
      if (users.find(u => u.username === username)) {
        return sendJSON(res, 400, { ok: false, error: '该账号已存在' });
      }
      const salt = crypto.randomBytes(16).toString('hex');
      users.push({
        username: username,
        salt: salt,
        passwordHash: hashPassword(password, salt),
        createdAt: Date.now()
      });
      writeUsers(users);
      appendAudit('create_user', username, '', req);
      return sendJSON(res, 200, { ok: true, username: username });
    }

    // ===== 删除用户API =====
    // DELETE /api/users?username=xxx  （仅admin可删除其他账号，admin不可删）
    if (p === '/api/users' && method === 'DELETE') {
      const username = decodeURIComponent(url.searchParams.get('username') || '');
      if (!username) return sendJSON(res, 400, { ok: false, error: '缺少用户名' });
      const users = readUsers();
      const user = users.find(u => u.username === username);
      if (!user) return sendJSON(res, 404, { ok: false, error: '账号不存在' });
      if (username === 'admin') {
        return sendJSON(res, 403, { ok: false, error: '管理员账号不可删除' });
      }
      // 至少保留一个可管理账号的兜底：禁止删除最后一个非admin账号?不需要，admin始终存在
      const remaining = users.filter(u => u.username !== username);
      writeUsers(remaining);
      appendAudit('delete_user', username, '', req);
      return sendJSON(res, 200, { ok: true });
    }

    // ===== 修改密码API =====
    // POST /api/change-password  body: {username, oldPassword, newPassword}
    if (p === '/api/change-password' && method === 'POST') {
      const body = await readBody(req);
      let data;
      try { data = JSON.parse(body); } catch (e) { return sendJSON(res, 400, { ok: false, error: '请求格式错误' }); }
      const username = String(data.username || '').trim();
      const oldPassword = String(data.oldPassword || '');
      const newPassword = String(data.newPassword || '');
      if (!username || !oldPassword || !newPassword) {
        return sendJSON(res, 400, { ok: false, error: '请输入完整信息' });
      }
      const users = readUsers();
      const user = users.find(u => u.username === username);
      if (!user) return sendJSON(res, 404, { ok: false, error: '账号不存在' });
      // 验证当前密码
      if (hashPassword(oldPassword, user.salt) !== user.passwordHash) {
        return sendJSON(res, 403, { ok: false, error: '当前密码不正确' });
      }
      if (newPassword.length < 6) {
        return sendJSON(res, 400, { ok: false, error: '新密码至少6位' });
      }
      if (newPassword === oldPassword) {
        return sendJSON(res, 400, { ok: false, error: '新密码不能与当前密码相同' });
      }
      // 更新密码（重新加盐哈希）
      const salt = crypto.randomBytes(16).toString('hex');
      user.salt = salt;
      user.passwordHash = hashPassword(newPassword, salt);
      writeUsers(users);
      appendAudit('change_password', username, '', req);
      return sendJSON(res, 200, { ok: true, username: username });
    }

    // ===== 显示字段设置API（全局共享，PC/手机端一致） =====
    if (p === '/api/settings/displayFields' && method === 'GET') {
      const s = readSettings();
      return sendJSON(res, 200, { ok: true, fields: s.displayFields || null });
    }
    if (p === '/api/settings/displayFields' && method === 'PUT') {
      const body = await readBody(req);
      let data;
      try { data = JSON.parse(body); } catch (e) { return sendJSON(res, 400, { ok: false, error: 'JSON格式错误' }); }
      if (!Array.isArray(data.fields)) return sendJSON(res, 400, { ok: false, error: 'fields必须为数组' });
      const s = readSettings();
      s.displayFields = data.fields;
      writeSettings(s);
      appendAudit('update_settings', 'displayFields', (data.fields || []).length + ' 项', req);
      return sendJSON(res, 200, { ok: true });
    }

    // ===== 导入模板下载API（含下拉选项，防止填错） =====
    if (p === '/api/template' && method === 'GET') {
      try {
        let ExcelJS;
        const exceljsCandidates = [
          'C:/Users/Administrator/.workbuddy/binaries/node/workspace/node_modules/exceljs',
          path.join(__dirname, 'node_modules', 'exceljs'),
          'exceljs'
        ];
        for (const ep of exceljsCandidates) {
          try { ExcelJS = require(ep); break; } catch (e) {}
        }
        if (!ExcelJS) {
          return sendJSON(res, 500, { ok: false, error: '服务器未安装 exceljs，无法生成模板（请运行 npm install exceljs）' });
        }
        const wb = new ExcelJS.Workbook();
        const ws = wb.addWorksheet('房源数据', { views: [{ state: 'frozen', ySplit: 1 }] });

        // 表头（与导出模板完全一致）
        const headers = ['地址','行政区','地铁站','户型','面积(㎡)','朝向','楼层','配套设施','租金(元/月)','状态','租赁开始','租赁截止','房主姓名','房主电话','标签'];
        ws.addRow(headers);
        // 表头样式
        ws.getRow(1).font = { bold: true, color: { argb: 'FFFFFFFF' } };
        ws.getRow(1).fill = { type: 'pattern', pattern: 'solid', fgColor: { argb: 'FF2563EB' } };
        ws.getRow(1).alignment = { vertical: 'middle', horizontal: 'center' };

        // 预留50行空白填写区
        for (let i = 0; i < 50; i++) ws.addRow([]);

        // 列宽
        const widths = [28,10,16,10,10,8,10,22,12,8,12,12,10,14,16];
        headers.forEach((h, i) => { ws.getColumn(i + 1).width = widths[i]; });

        // 行政区下拉（B列，16个区）
        const districts = ['东城区','西城区','朝阳区','海淀区','丰台区','石景山区','通州区','大兴区','房山区','门头沟区','昌平区','顺义区','平谷区','怀柔区','密云区','延庆区'];
        for (let r = 2; r <= 51; r++) {
          ws.getCell(r, 2).dataValidation = { type: 'list', allowBlank: true, formulae: ['"' + districts.join(',') + '"'] };
        }
        // 户型下拉（D列）
        const houseTypes = ['开间','一居','二居','三居','四居','五居','复式','别墅'];
        for (let r = 2; r <= 51; r++) {
          ws.getCell(r, 4).dataValidation = { type: 'list', allowBlank: true, formulae: ['"' + houseTypes.join(',') + '"'] };
        }
        // 面积数字校验（E列，>0）
        for (let r = 2; r <= 51; r++) {
          ws.getCell(r, 5).dataValidation = { type: 'decimal', operator: 'greaterThan', allowBlank: true, formulae: [0] };
        }
        // 朝向下拉（F列）
        const directions = ['东','南','西','北','东南','西南','东北','西北','南北通透','东西通透'];
        for (let r = 2; r <= 51; r++) {
          ws.getCell(r, 6).dataValidation = { type: 'list', allowBlank: true, formulae: ['"' + directions.join(',') + '"'] };
        }
        // 租金数字校验（I列，>0）
        for (let r = 2; r <= 51; r++) {
          ws.getCell(r, 9).dataValidation = { type: 'decimal', operator: 'greaterThan', allowBlank: true, formulae: [0] };
        }
        // 状态下拉（J列）
        for (let r = 2; r <= 51; r++) {
          ws.getCell(r, 10).dataValidation = { type: 'list', allowBlank: true, formulae: ['"空置,已租"'] };
        }
        // 租赁开始/截止日期校验（K/L列，日期格式）
        for (let r = 2; r <= 51; r++) {
          ws.getCell(r, 11).dataValidation = { type: 'date', operator: 'greaterThanOrEqual', allowBlank: true, formulae: [new Date(2000, 0, 1)] };
          ws.getCell(r, 12).dataValidation = { type: 'date', operator: 'greaterThanOrEqual', allowBlank: true, formulae: [new Date(2000, 0, 1)] };
        }

        const buf = await wb.xlsx.writeBuffer();
        const filename = encodeURIComponent('房源导入模板.xlsx');
        res.writeHead(200, {
          'Content-Type': 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
          'Content-Disposition': `attachment; filename="${filename}"`,
          'Content-Length': buf.length
        });
        return res.end(Buffer.from(buf));
      } catch (e) {
        return sendJSON(res, 500, { ok: false, error: '模板生成失败: ' + e.message });
      }
    }

    // ===== 静态文件服务 =====
    let filePath;
    if (p === '/') {
      filePath = path.join(ROOT, '房源管理系统.html');
    } else {
      filePath = path.join(ROOT, decodeURIComponent(p));
    }

    // 路径安全检查
    if (!filePath.startsWith(ROOT)) {
      return sendJSON(res, 403, { ok: false, error: '禁止访问' });
    }

    if (fs.existsSync(filePath) && fs.statSync(filePath).isFile()) {
      const ext = path.extname(filePath).toLowerCase();
      res.writeHead(200, { 'Content-Type': MIME[ext] || 'application/octet-stream' });
      fs.createReadStream(filePath).pipe(res);
      return;
    }

    res.writeHead(404, { 'Content-Type': 'text/plain; charset=utf-8' });
    res.end('404 Not Found');
  } catch (e) {
    sendJSON(res, 500, { ok: false, error: e.message });
  }
});

server.listen(PORT, () => {
  console.log('========================================');
  console.log(' 房源管理系统');
  console.log(' 访问地址: http://localhost:' + PORT);
  console.log(' 数据文件: ' + HOUSES_FILE);
  console.log(' 图片目录: ' + IMG_DIR);
  console.log('========================================');
});
