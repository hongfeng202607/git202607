// 系统配置
module.exports = {
  // 服务端口
  PORT: process.env.PORT || 3000,

  // 数据库
  DB: {
    host: process.env.DB_HOST || 'localhost',
    port: parseInt(process.env.DB_PORT || '5432'),
    database: process.env.DB_NAME || 'customerlink',
    user: process.env.DB_USER || 'postgres',
    password: process.env.DB_PASSWORD || '123456',

    // pg_dump 可执行文件路径（Windows需完整路径，如 C:/PostgreSQL/16/bin/pg_dump.exe）
    pg_dump_path: process.env.PG_DUMP_PATH || 'F:/PostgreSQL/bin/pg_dump.exe'
  },

  // Redis（用于缓存，非必需）
  REDIS: {
    host: process.env.REDIS_HOST || 'localhost',
    port: parseInt(process.env.REDIS_PORT || '6379')
  },

  // JWT
  JWT_SECRET: process.env.JWT_SECRET || 'customerlink-dev-secret-key-2026',

  // 微信（阶段二填写）
  WECHAT: {
    appId: process.env.WX_APPID || '',
    appSecret: process.env.WX_APPSECRET || '',
    token: process.env.WX_TOKEN || 'wechatToken123',
    encodingAESKey: process.env.WX_ENCODING_AES_KEY || ''
  },

  // 技能分组映射（URL参数 → skill_groups.id）
  SKILL_MAP: {
    order:      { groupId: 1, label: '订单咨询' },
    after_sale: { groupId: 2, label: '售后服务' },
    complaint:  { groupId: 3, label: '投诉建议' },
    activity:   { groupId: 4, label: '活动咨询' },
    other:      { groupId: 5, label: '其他咨询' }
  },

  // 访客页面地址（微信引导消息中用）
  VISITOR_URL: process.env.VISITOR_URL || 'http://localhost:3000/visitor'
}
