const { Pool } = require('pg');

const pool = new Pool({
  host: 'localhost',
  port: 5432,
  database: 'customerlink',
  user: 'postgres',
  password: '123456'
});

pool.query("UPDATE agents SET status = 'offline' WHERE status = 'online'")
  .then(r => {
    console.log('已重置 ' + r.rowCount + ' 个客服为离线状态');
    process.exit(0);
  })
  .catch(e => {
    console.error('失败:', e.message);
    process.exit(1);
  });
