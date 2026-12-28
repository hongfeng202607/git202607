<template>
  <div class="admin-page">
    <aside class="admin-sidebar">
      <h3>LinkChat <span class="admin-version" @click="showAdminChangelog = true" title="版本更新说明">v1.0.6</span></h3>
      <div class="admin-info" v-if="agentStore.currentAgent">
        <div class="admin-name">{{ agentStore.currentAgent.name }}</div>
      </div>
      <nav>
        <a :class="['nav-item', tab === 'agents' && 'active']" @click="tab = 'agents'">客服管理</a>
        <a :class="['nav-item', tab === 'replies' && 'active']" @click="tab = 'replies'; loadReplyGroups()">快捷回复</a>
        <a :class="['nav-item', tab === 'auto' && 'active']" @click="tab = 'auto'; loadAutoReplies('no_agent'); loadBhConfig()">自动回复</a>
        <a :class="['nav-item', tab === 'skills' && 'active']" @click="tab = 'skills'; loadSkillGroups()">技能分组</a>
        <a :class="['nav-item', tab === 'dashboard' && 'active']" @click="tab = 'dashboard'; loadDashboard()">数据看板</a>
        <a :class="['nav-item', tab === 'backup' && 'active']" @click="tab = 'backup'; loadBackups(); loadBackupSchedule()" v-if="agentStore.currentAgent?.role === 'admin'">备份管理</a>
      </nav>
      <div class="nav-footer" @click="goBack">
        <svg class="back-icon" viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><polyline points="15 18 9 12 15 6"/></svg>
        <span>返回工作台</span>
      </div>
    </aside>

    <main class="admin-main">
      <!-- 客服管理 -->
      <section v-if="tab === 'agents'">
        <div class="section-header">
          <h2>客服管理</h2>
          <button class="btn-primary" @click="showAddAgent = true">+ 添加客服</button>
        </div>

        <table class="admin-table">
          <tr>
            <th>账号</th><th>姓名</th><th>角色</th><th>所属分组</th><th>状态</th><th>最大接待</th><th>创建时间</th><th>操作</th>
          </tr>
          <tr v-for="a in agents" :key="a.id">
            <td>{{ a.username }}</td>
            <td>{{ a.name }}</td>
            <td><span :class="'role-' + a.role">{{ a.role === 'manager' ? '普通管理员' : a.role === 'admin' ? '超级管理员' : '客服' }}</span></td>
            <td><span class="skill-tags">{{ a.skill_groups || '-' }}</span></td>
            <td><span :class="'status-' + a.status">{{ statusText(a.status) }}</span></td>
            <td>{{ a.max_session }}</td>
            <td>{{ formatDate(a.created_at) }}</td>
            <td>
              <button class="btn-sm" @click="editAgent(a)">编辑</button>
              <button class="btn-danger-sm" @click="deleteAgent(a)">删除</button>
              <button class="btn-warn-sm" v-if="agentStore.currentAgent?.role === 'admin'" @click="forceLogoutAgent(a)">清退</button>
            </td>
          </tr>
          <tr v-if="agents.length === 0"><td colspan="8" class="empty-cell">暂无客服</td></tr>
        </table>
      </section>

      <!-- 快捷回复 -->
      <section v-if="tab === 'replies'">
        <div class="section-header">
          <h2>快捷回复管理</h2>
          <button class="btn-primary" @click="showAddReply = true; newReply.groupId = currentGroup?.id || null">+ 添加快捷回复</button>
        </div>

        <div class="reply-groups">
          <div
            v-for="g in replyGroups"
            :key="g.id"
            :class="['group-card', g.id === currentGroup?.id && 'active']"
            @click="selectGroup(g)"
          >
            <span class="group-name">{{ g.name }}</span>
            <span class="group-count">{{ g.reply_count || 0 }}条</span>
            <button class="group-del" @click.stop="deleteGroup(g)" title="删除分组">✕</button>
          </div>
          <div class="group-card add" @click="showAddGroup = true">+ 新建分组</div>
        </div>

        <table class="admin-table" v-if="currentGroup">
          <tr><th>标题</th><th>内容</th><th>操作</th></tr>
          <tr v-for="r in currentReplies" :key="r.id">
            <td>{{ r.title }}</td>
            <td class="reply-content">{{ r.content }}</td>
            <td>
              <button class="btn-sm" @click="editReply(r)">编辑</button>
              <button class="btn-danger-sm" @click="deleteReply(r.id)">删除</button>
            </td>
          </tr>
          <tr v-if="currentReplies.length === 0"><td colspan="3" class="empty-cell">该分组暂无快捷回复</td></tr>
        </table>
      </section>

      <!-- 自动回复 -->
      <section v-if="tab === 'auto'">
        <div class="section-header">
          <h2>自动回复配置</h2>
          <button class="btn-primary" @click="showAddAuto = true; autoForm.triggerType = autoTab">+ 添加{{ {no_agent:'自动回复',welcome:'欢迎语',first_msg:'留言确认',off_hours:'非工作时间回复'}[autoTab] || '自动回复' }}</button>
        </div>
        <div class="reply-groups" style="margin-bottom:16px;">
          <div :class="['group-card', autoTab === 'no_agent' && 'active']" @click="autoTab = 'no_agent'; loadAutoReplies('no_agent')">
            <span class="group-name">无客服时回复</span>
          </div>
          <div :class="['group-card', autoTab === 'welcome' && 'active']" @click="autoTab = 'welcome'; loadAutoReplies('welcome')">
            <span class="group-name">分配客服时欢迎语</span>
          </div>
          <div :class="['group-card', autoTab === 'first_msg' && 'active']" @click="autoTab = 'first_msg'; loadAutoReplies('first_msg')">
            <span class="group-name">首次留言确认</span>
          </div>
          <div :class="['group-card', autoTab === 'off_hours' && 'active']" @click="autoTab = 'off_hours'; loadAutoReplies('off_hours')">
            <span class="group-name">非工作时间回复</span>
          </div>
        </div>
        <table class="admin-table">
          <tr><th>关键词</th><th>回复内容</th><th>状态</th><th>操作</th></tr>
          <tr v-for="r in autoReplies" :key="r.id">
            <td>{{ r.keyword || '(默认)' }}</td>
            <td class="reply-content">{{ r.content }}</td>
            <td>{{ r.is_active ? '启用' : '停用' }}</td>
            <td>
              <button class="btn-sm" @click="editAutoReply(r)">编辑</button>
              <button class="btn-danger-sm" @click="toggleAutoReply(r.id, !r.is_active)">{{ r.is_active ? '停用' : '启用' }}</button>
              <button class="btn-danger-sm" @click="deleteAutoReply(r)">删除</button>
            </td>
          </tr>
          <tr v-if="autoReplies.length === 0"><td colspan="4" class="empty-cell">暂无{{ {no_agent:'自动回复',welcome:'欢迎语',first_msg:'首次留言确认',off_hours:'非工作时间回复'}[autoTab] || '自动回复' }}</td></tr>
        </table>

        <!-- 工作时间设置（仅非工作时间回复 Tab 显示） -->
        <div class="bh-section" v-if="autoTab === 'off_hours'">
          <div class="section-header" style="margin-bottom:12px;">
            <h3 style="font-size:15px;">工作时间设置</h3>
          </div>
          <div class="bh-row">
            <label class="bh-label">启用非工作时间回复</label>
            <input type="checkbox" v-model="bhConfig.enabled">
          </div>
          <div class="bh-row">
            <label class="bh-label">工作日</label>
            <span class="bh-days">
              <label v-for="(d, i) in dayLabels" :key="i" :class="['bh-day', bhConfig.days.includes(d.val) && 'active']" @click="toggleBhDay(d.val)">{{ d.name }}</label>
            </span>
          </div>
          <div class="bh-row">
            <label class="bh-label">时间段</label>
            <input type="time" v-model="bhConfig.startTime" style="width:120px;">
            <span style="margin:0 6px;color:#888;">至</span>
            <input type="time" v-model="bhConfig.endTime" style="width:120px;">
            <button class="btn-sm" style="margin-left:12px;" @click="saveBhConfig">保存工作时间</button>
          </div>
        </div>
      </section>

      <!-- 技能分组 -->
      <section v-if="tab === 'skills'">
        <div class="section-header">
          <h2>技能分组管理</h2>
          <button class="btn-primary" @click="addSkillGroup">+ 添加技能组</button>
        </div>
        <table class="admin-table">
          <tr><th>技能组</th><th>说明</th><th>客服数</th><th>兜底组</th><th>操作</th></tr>
          <tr v-for="g in skillGroups" :key="g.id">
            <td>{{ g.name }}</td>
            <td>{{ g.description || '-' }}</td>
            <td>{{ g.agent_count || 0 }}</td>
            <td>{{ g.is_fallback ? '✅' : '-' }}</td>
            <td>
              <button class="btn-sm" @click="editSkillGroup(g)">编辑</button>
              <button class="btn-sm" @click="manageSkillAgents(g)">分配客服</button>
              <button class="btn-danger-sm" @click="deleteSkillGroup(g)">删除</button>
            </td>
          </tr>
          <tr v-if="skillGroups.length === 0"><td colspan="5" class="empty-cell">暂无技能组</td></tr>
        </table>

        <!-- 编辑技能组弹窗 -->
        <div class="modal" v-if="showEditSkill" @click.self="showEditSkill = false">
          <div class="modal-box">
            <h4>{{ skillForm.id ? '编辑' : '添加' }}技能组</h4>
            <input v-model="skillForm.name" placeholder="名称" />
            <input v-model="skillForm.description" placeholder="说明" />
            <label class="fallback-label">
              <input type="checkbox" v-model="skillForm.isFallback" />
              设为兜底组（无匹配时回退到此组）
            </label>
            <div class="modal-actions">
              <button class="btn-primary" @click="saveSkillGroup">保存</button>
              <button @click="showEditSkill = false">取消</button>
            </div>
          </div>
        </div>

        <!-- 分配客服弹窗 -->
        <div class="modal" v-if="showAssignSkill" @click.self="showAssignSkill = false">
          <div class="modal-box">
            <h4>为「{{ assignSkillGroupName }}」分配客服</h4>
            <div class="skill-agent-list">
              <div v-for="a in allAgents" :key="a.id" class="skill-agent-row">
                <input type="checkbox" :checked="agentSkillIds.has(a.id)" @change="toggleAgentSkill(a.id)" />
                <span class="agent-name">{{ a.name }}</span>
                <span class="agent-username">{{ a.username }}</span>
              </div>
            </div>
            <div class="modal-actions">
              <button class="btn-primary" @click="finishAssignSkill">完成</button>
            </div>
          </div>
        </div>
      </section>

      <!-- 数据看板 -->
      <section v-if="tab === 'dashboard'">
        <div class="db-header-sticky">
          <div class="section-header">
            <h2>📊 数据看板</h2>
            <div class="header-right">
              <button class="btn-primary" @click="exportExcel">导出Excel</button>
            </div>
          </div>

          <!-- 统计卡片 -->
          <div class="db-stats" v-if="dashboardStats">
            <div class="db-stat-card">
              <div class="db-stat-label">本年访客量</div>
              <div class="db-stat-value">{{ dashboardStats.year.visitorCount }}</div>
              <div class="db-stat-trend">年度累计</div>
            </div>
            <div class="db-stat-card">
              <div class="db-stat-label">本年接待量</div>
              <div class="db-stat-value">{{ dashboardStats.year.sessionCount }}</div>
              <div class="db-stat-trend">年度累计</div>
            </div>
            <div class="db-stat-card">
              <div class="db-stat-label">本月访客量</div>
              <div class="db-stat-value">{{ dashboardStats.month.visitorCount }}</div>
              <div class="db-stat-trend">月度累计</div>
            </div>
            <div class="db-stat-card">
              <div class="db-stat-label">本月接待量</div>
              <div class="db-stat-value">{{ dashboardStats.month.sessionCount }}</div>
              <div class="db-stat-trend">月度累计</div>
            </div>
          </div>

          <!-- 过滤条 -->
          <div class="db-filter">
            <input v-model="dashboardSearch" placeholder="搜索访客名..." @input="debouncedSearch" />
            <input type="date" v-model="dashboardDateFrom" @change="loadDashboardDetails(1)" title="开始日期" />
            <input type="date" v-model="dashboardDateTo" @change="loadDashboardDetails(1)" title="结束日期" />
            <select v-model="dashboardAgentFilter" @change="loadDashboardDetails(1)">
              <option value="">全部客服</option>
              <option v-for="a in allAgents.filter(a => a.role !== 'admin')" :key="a.id" :value="a.name">{{ a.name }}</option>
            </select>
          </div>
        </div>

        <!-- 明细表格 -->
        <div class="db-table-wrap">
          <div class="db-table-header">
            <h3>会话明细记录</h3>
            <span class="db-count" v-if="dashboardTotal">共 {{ dashboardTotal }} 条</span>
          </div>
          <table class="admin-table">
            <thead>
              <tr><th>日期</th><th>访客</th><th>归属地</th><th>客服</th><th>消息数</th><th>有效</th><th>优质</th></tr>
            </thead>
            <tbody>
              <tr v-for="r in dashboardRows" :key="r.id">
                <td>{{ r.date }}</td>
                <td>{{ r.visitorName }}</td>
                <td>{{ r.province }}{{ r.city }}</td>
                <td>{{ r.agentName }}</td>
                <td>{{ r.msgCount }}</td>
                <td><span :class="['db-tag', r.valid ? 'valid' : 'invalid']">{{ r.valid ? '有效' : '无效' }}</span></td>
                <td><span :class="['db-tag', r.quality ? 'quality' : 'invalid']">{{ r.quality ? '优质' : '-' }}</span></td>
              </tr>
              <tr v-if="dashboardRows.length === 0"><td colspan="7" class="empty-cell">暂无数据</td></tr>
            </tbody></table>
          <div class="db-pagination" v-if="dashboardTotal > dashboardPageSize">
            <span class="page-nav" :class="{ disabled: dashboardPage === 1 }" @click="dashboardPage > 1 && loadDashboardDetails(1)">首页</span>
            <span :class="{ active: dashboardPage === n }" v-for="n in dashboardPageCount" :key="n" @click="loadDashboardDetails(n)">{{ n }}</span>
            <span class="page-nav" :class="{ disabled: dashboardPage === dashboardPageCount }" @click="dashboardPage < dashboardPageCount && loadDashboardDetails(dashboardPage + 1)">下一页</span>
          </div>
        </div>
      </section>

      <!-- 备份管理 -->
      <section v-if="tab === 'backup'">
        <div class="section-header">
          <h2>备份管理</h2>
          <button class="btn-primary" @click="manualBackup" :disabled="backupLoading">{{ backupLoading ? '备份中...' : '立即备份' }}</button>
        </div>

        <div class="backup-schedule">
          <div class="sch-row">
            <label>自动备份</label>
            <input type="checkbox" v-model="backupSchedule.enabled">
            <span class="sch-hint">启用后按计划执行 pg_dump</span>
          </div>
          <div class="sch-row">
            <label>频率</label>
            <select v-model="backupSchedule.frequency"><option value="daily">每天</option><option value="weekly">每周</option><option value="monthly">每月</option></select>
            <label style="min-width:auto;">时间</label>
            <input type="time" v-model="backupSchedule.time">
            <label style="min-width:auto;">保留</label>
            <input type="number" v-model.number="backupSchedule.retentionDays" min="1" style="width:60px;">
            <span>天</span>
          </div>
          <div class="sch-row">
            <label>备份路径</label>
            <input type="text" v-model="backupSchedule.backupDir" placeholder="留空使用默认路径" readonly style="width:240px;background:#f5f5f5;cursor:pointer;" @click="openDirBrowser">
            <button class="btn-sm" @click="openDirBrowser">浏览</button>
            <button class="btn-sm" @click="saveBackupSchedule">保存计划</button>
          </div>
        </div>

        <!-- 目录选择弹窗 -->
        <div class="modal" v-if="showDirBrowser" @click.self="closeDirBrowser">
          <div class="modal-box" style="width:520px;">
            <h4>选择备份目录</h4>
            <div class="dir-breadcrumb">
              <span v-for="(seg, i) in dirPathParts" :key="i" class="dir-seg" @click="navigateDir(seg.path)">{{ seg.name }}</span>
              <span v-if="dirPathParts.length === 0" style="color:#999;">选择驱动器</span>
            </div>
            <div class="dir-list">
              <div v-if="dirDrives.length > 0 && dirPathParts.length === 0" class="dir-empty-hint">请选择驱动器</div>
              <div class="dir-item dir-up" v-if="dirPathParts.length > 0" @click="goUpDir">
                <span class="dir-icon">⬆</span>
                <span class="dir-name" style="color:#07c160;">返回上级</span>
              </div>
              <div class="dir-item" v-for="d in dirDirs" :key="d.path" @click="navigateDir(d.path)" @dblclick="selectDir(d.path)">
                <span class="dir-icon">📁</span>
                <span class="dir-name">{{ d.name }}</span>
              </div>
              <div v-if="dirDrives.length > 0 && dirDirs.length === 0 && dirPathParts.length > 0" class="dir-empty-hint">空目录</div>
              <!-- 驱动器列表（根层级） -->
              <div class="dir-item" v-for="drv in dirDrives" :key="drv" @click="navigateDir(drv)" @dblclick="selectDir(drv)" v-if="dirPathParts.length === 0">
                <span class="dir-icon">💿</span>
                <span class="dir-name">{{ drv }}</span>
              </div>
            </div>
            <div class="modal-actions">
              <span class="dir-selected" v-if="dirSelected">已选：{{ dirSelected }}</span>
              <button class="btn-primary" @click="confirmDir" :disabled="!dirSelected">选择此目录</button>
              <button @click="closeDirBrowser">取消</button>
            </div>
          </div>
        </div>

        <table class="admin-table">
          <tr><th style="width:14%">文件名</th><th style="width:48%">备份路径</th><th style="width:10%">大小</th><th style="width:18%">创建时间</th><th style="width:10%">操作</th></tr>
          <tr v-for="b in backups" :key="b.filename">
            <td class="backup-filename">{{ b.filename }}</td>
            <td class="backup-filepath">{{ b.filepath }}</td>
            <td>{{ formatSize(b.size) }}</td>
            <td>{{ formatDateTime(b.createdAt) }}</td>
            <td>
              <div class="action-group">
                <button class="btn-sm restore-btn" @click="restoreBackup(b.filename)">还原</button>
                <button class="btn-danger-sm" @click="deleteBackup(b.filename)">删除</button>
              </div>
            </td>
          </tr>
          <tr v-if="backups.length === 0 && !backupLoading"><td colspan="5" class="empty-cell">暂无备份文件</td></tr>
        </table>
      </section>
    </main>

    <!-- 添加客服弹窗 -->
    <div class="modal" v-if="showAddAgent" @click.self="showAddAgent = false">
      <div class="modal-box">
        <h4>添加客服</h4>
        <input v-model="newAgent.name" placeholder="姓名" />
        <input v-model="newAgent.username" placeholder="登录账号" />
        <input v-model="newAgent.password" type="password" placeholder="密码 (默认123456)" />
        <div class="form-label">角色</div>
        <select v-model="newAgent.role" class="role-select">
          <option value="agent">客服</option>
          <option value="manager">普通管理员</option>
        </select>
        <div class="modal-actions">
          <button class="btn-primary" @click="addAgent">添加</button>
          <button @click="showAddAgent = false">取消</button>
        </div>
      </div>
    </div>


    <!-- 编辑客服弹窗 -->
    <div class="modal" v-if="showEditAgent" @click.self="showEditAgent = false">
      <div class="modal-box">
        <h4>编辑客服</h4>
        <input v-model="editForm.name" placeholder="姓名" />
        <input v-model="editForm.maxSession" type="number" placeholder="最大接待数" />
        <input v-model="editForm.password" type="password" placeholder="新密码 (留空不改)" />
        <div class="form-label">角色</div>
        <select v-model="editForm.role" class="role-select">
          <option value="agent">客服</option>
          <option value="manager">普通管理员</option>
        </select>
        <div class="form-label">所属技能分组</div>
        <div class="skill-check-list">
          <label v-for="g in editSkillGroups" :key="g.id" class="skill-check-item">
            <input type="checkbox" :value="g.id" v-model="editForm.skillGroupIds" />
            {{ g.name }}
          </label>
          <div v-if="editSkillGroups.length === 0" class="empty-hint">暂无技能组</div>
        </div>
        <div class="modal-actions">
          <button class="btn-primary" @click="saveEditAgent">保存</button>
          <button @click="showEditAgent = false">取消</button>
        </div>
      </div>
    </div>

    <!-- 添加分组弹窗 -->
    <div class="modal" v-if="showAddGroup" @click.self="showAddGroup = false">
      <div class="modal-box">
        <h4>新建分组</h4>
        <input v-model="newGroupName" placeholder="分组名称" />
        <div class="modal-actions">
          <button class="btn-primary" @click="addGroup">创建</button>
          <button @click="showAddGroup = false">取消</button>
        </div>
      </div>
    </div>

    <!-- 添加快捷回复弹窗 -->
    <div class="modal" v-if="showAddReply" @click.self="showAddReply = false">
      <div class="modal-box">
        <h4>添加快捷回复</h4>
        <select v-model="newReply.groupId">
          <option v-for="g in replyGroups" :key="g.id" :value="g.id">{{ g.name }}</option>
        </select>
        <input v-model="newReply.title" placeholder="标题" />
        <textarea v-model="newReply.content" placeholder="回复内容" rows="3"></textarea>
        <div class="modal-actions">
          <button class="btn-primary" @click="addReply">添加</button>
          <button @click="showAddReply = false">取消</button>
        </div>
      </div>
    </div>

    <!-- 编辑快捷回复弹窗 -->
    <div class="modal" v-if="showEditReply" @click.self="showEditReply = false">
      <div class="modal-box">
        <h4>编辑快捷回复</h4>
        <input v-model="editReplyForm.title" placeholder="标题" />
        <textarea v-model="editReplyForm.content" placeholder="回复内容" rows="3"></textarea>
        <div class="modal-actions">
          <button class="btn-primary" @click="saveEditReply">保存</button>
          <button @click="showEditReply = false">取消</button>
        </div>
      </div>
    </div>

    <!-- 添加/编辑自动回复弹窗 -->
    <div class="modal" v-if="showAddAuto" @click.self="showAddAuto = false">
      <div class="modal-box">
        <h4>{{ editingAuto?.id ? '编辑' : '添加' }}自动回复</h4>
        <input v-model="autoForm.keyword" placeholder="关键词（留空=默认回复）" />
        <textarea v-model="autoForm.content" placeholder="回复内容" rows="3"></textarea>
        <div class="modal-actions">
          <button class="btn-primary" @click="saveAutoReply">保存</button>
          <button @click="showAddAuto = false">取消</button>
        </div>
      </div>
    </div>

    <!-- 版本更新说明弹窗 -->
    <div class="modal" v-if="showAdminChangelog" @click.self="showAdminChangelog = false">
      <div class="modal-box changelog-box">
        <h4>版本更新说明</h4>
        <div class="changelog-list">
          <div class="changelog-version" v-for="ver in changelog" :key="ver.version">
            <div class="changelog-version-title">{{ ver.version }}<template v-if="ver.date">（{{ ver.date }}）</template><template v-else>（{{ ver.label }}）</template></div>
            <ul class="changelog-items">
              <li v-for="item in ver.items" :key="item.text">
                <span :class="['tag-' + item.type]">{{ typeLabel(item.type) }}</span> {{ item.text }}
              </li>
            </ul>
          </div>
        </div>
        <button @click="showAdminChangelog = false">关闭</button>
      </div>
    </div>
  </div>
</template>

<script setup>
import { ref, computed, onMounted } from 'vue'
import { useRouter } from 'vue-router'
import { useAgentStore } from '../stores/agent'
import changelog from '../changelog'
function typeLabel(t) { return { fix: '修复', add: '新增', opt: '优化' }[t] || t }
import * as XLSX from 'xlsx'

const router = useRouter()
const agentStore = useAgentStore()

const tab = ref('agents')

// 客服
const agents = ref([])
const showAddAgent = ref(false)
const newAgent = ref({ name: '', username: '', password: '123456', role: 'agent' })
const showEditAgent = ref(false)
const editForm = ref({ id: null, name: '', maxSession: 5, password: '', skillGroupIds: [] })
const editSkillGroups = ref([])  // 技能组列表（编辑弹窗用）

// 快捷回复
const replyGroups = ref([])
const currentGroup = ref(null)
const currentReplies = ref([])
const showAddReply = ref(false)
const showAddGroup = ref(false)
const newGroupName = ref('')
const newReply = ref({ groupId: null, title: '', content: '' })
const showEditReply = ref(false)
const editReplyForm = ref({ id: null, title: '', content: '' })

// 自动回复
const autoReplies = ref([])
const showAddAuto = ref(false)
const editingAuto = ref(null)
const autoTab = ref('no_agent')
const autoForm = ref({ keyword: '', content: '', triggerType: 'no_agent' })

// 版本更新说明
const showAdminChangelog = ref(false)

// 数据看板
const dashboardStats = ref(null)
const dashboardRows = ref([])
const dashboardTotal = ref(0)
const dashboardPage = ref(1)
const dashboardPageSize = ref(10)
const dashboardSearch = ref('')
const dashboardAgentFilter = ref('')
const dashboardDateFrom = ref('')
const dashboardDateTo = ref('')
let dashboardSearchTimer = null

const dashboardPageCount = computed(() => Math.ceil(dashboardTotal.value / dashboardPageSize.value))

async function loadDashboard() {
  // 默认当月第一天到最后一天（使用本地时间，避免 UTC 偏移导致日期错误）
  const now = new Date()
  const y = now.getFullYear(), m = now.getMonth()
  const pad = (n) => String(n).padStart(2, '0')
  dashboardDateFrom.value = `${y}-${pad(m + 1)}-01`
  dashboardDateTo.value = `${y}-${pad(m + 1)}-${pad(new Date(y, m + 1, 0).getDate())}`
  await loadAllAgents()  // 加载客服列表供筛选用
  try {
    const [statsRes, detailRes] = await Promise.all([
      fetch('/visitor/api/dashboard/stats', { headers: headers.value }).then(r => r.json()),
      loadDashboardDetails(1)
    ])
    dashboardStats.value = statsRes
  } catch (e) {
    console.error('加载看板失败:', e)
  }
}

async function loadDashboardDetails(page) {
  dashboardPage.value = page || 1
  try {
    const params = new URLSearchParams({ page: dashboardPage.value, pageSize: dashboardPageSize.value })
    if (dashboardSearch.value) params.set('search', dashboardSearch.value)
    if (dashboardAgentFilter.value) params.set('agentFilter', dashboardAgentFilter.value)
    if (dashboardDateFrom.value) params.set('dateFrom', dashboardDateFrom.value)
    if (dashboardDateTo.value) params.set('dateTo', dashboardDateTo.value)
    const res = await fetch('/visitor/api/dashboard/details?' + params.toString(), { headers: headers.value })
    const data = await res.json()
    dashboardRows.value = data.rows
    dashboardTotal.value = data.total
  } catch (e) {
    console.error('加载明细失败:', e)
  }
}

function debouncedSearch() {
  clearTimeout(dashboardSearchTimer)
  dashboardSearchTimer = setTimeout(() => loadDashboardDetails(1), 300)
}

// 导出Excel
async function exportExcel() {
  try {
    const res = await fetch('/visitor/api/dashboard/export', { headers: headers.value })
    const rows = await res.json()
    if (rows.length === 0) { alert('暂无数据可导出'); return }
    const wb = XLSX.utils.book_new()
    const ws = XLSX.utils.json_to_sheet(rows)
    XLSX.utils.book_append_sheet(wb, ws, '会话明细')
    // 自动列宽
    const cols = Object.keys(rows[0])
    ws['!cols'] = cols.map(k => ({ wch: Math.max(k.length * 2, 12) }))
    XLSX.writeFile(wb, `会话明细_${new Date().toISOString().slice(0,10)}.xlsx`)
  } catch (e) {
    alert('导出失败: ' + e.message)
  }
}

const headers = computed(() => agentStore.getHeaders())

onMounted(async () => {
  if (!agentStore.isLoggedIn) {
    router.push('/agent')
    return
  }
  // 权限检查：仅 manager 和 admin 可访问管理后台
  if (agentStore.currentAgent?.role !== 'manager' && agentStore.currentAgent?.role !== 'admin') {
    router.push('/agent/workspace')
    return
  }
  await loadAgents()
  await loadReplyGroups()
  await loadAutoReplies()
})

function goBack() {
  router.push('/agent/workspace')
}

// === 客服管理 ===
async function loadAgents() {
  const res = await fetch('/visitor/api/auth/list', { headers: headers.value })
  agents.value = await res.json()
}

async function addAgent() {
  if (!newAgent.value.name || !newAgent.value.username) return
  const res = await fetch('/visitor/api/auth/create-batch', {
    method: 'POST',
    headers: headers.value,
    body: JSON.stringify({ agents: [newAgent.value] })
  })
  const data = await res.json()
  showAddAgent.value = false
  newAgent.value = { name: '', username: '', password: '123456' }
  await loadAgents()
}

async function editAgent(a) {
  editForm.value = { id: a.id, name: a.name, maxSession: a.max_session || 5, password: '', role: a.role || 'agent', skillGroupIds: [] }
  // 加载技能组列表
  const sgRes = await fetch('/visitor/api/skill-groups', { headers: headers.value })
  editSkillGroups.value = await sgRes.json()
  // 加载该客服已有的技能分配
  const skRes = await fetch(`/visitor/api/skill-groups/agents/${a.id}`, { headers: headers.value })
  const skills = await skRes.json()
  editForm.value.skillGroupIds = skills.map(s => s.group_id)
  showEditAgent.value = true
}

async function saveEditAgent() {
  const body = { name: editForm.value.name, maxSession: editForm.value.maxSession, role: editForm.value.role }
  if (editForm.value.password) body.password = editForm.value.password
  await fetch(`/visitor/api/auth/${editForm.value.id}`, {
    method: 'PUT',
    headers: headers.value,
    body: JSON.stringify(body)
  })
  // 同步技能分组
  const agentId = editForm.value.id
  const newIds = editForm.value.skillGroupIds
  // 获取当前分配的技能
  const curRes = await fetch(`/visitor/api/skill-groups/agents/${agentId}`, { headers: headers.value })
  const curSkills = await curRes.json()
  const curIds = curSkills.map(s => s.group_id)
  // 删除去掉的
  for (const s of curSkills) {
    if (!newIds.includes(s.group_id)) {
      await fetch(`/visitor/api/skill-groups/agents/${s.agent_skill_id}`, { method: 'DELETE', headers: headers.value })
    }
  }
  // 添加新增的
  for (const gid of newIds) {
    if (!curIds.includes(gid)) {
      await fetch('/visitor/api/skill-groups/agents', {
        method: 'POST',
        headers: headers.value,
        body: JSON.stringify({ agentId, skillGroupId: gid })
      })
    }
  }
  showEditAgent.value = false
  await loadAgents()
}

async function deleteAgent(a) {
  if (!confirm(`确定要删除客服「${a.name}」吗？删除后不可恢复。`)) return
  const res = await fetch(`/visitor/api/auth/${a.id}`, { method: 'DELETE', headers: headers.value })
  const data = await res.json()
  if (!data.success) {
    alert(data.error || '删除失败')
  }
  await loadAgents()
}

// 强制清退客服
async function forceLogoutAgent(a) {
  if (!confirm(`确定要清退客服「${a.name}」吗？该客服将被强制下线，但账号保留可重新登录。`)) return
  const res = await fetch(`/visitor/api/admin/agents/${a.id}/force-logout`, { method: 'POST', headers: headers.value })
  const data = await res.json()
  if (data.success) {
    await loadAgents()
  } else {
    alert(data.error || '清退失败')
  }
}

// ========== 备份管理 ==========
const backups = ref([])
const backupLoading = ref(false)
const backupSchedule = ref({ enabled: false, frequency: 'daily', time: '03:00', retentionDays: 30, backupDir: '' })

async function loadBackups() {
  const res = await fetch('/visitor/api/admin/backups', { headers: headers.value })
  const data = await res.json()
  backups.value = Array.isArray(data.files) ? data.files : []
}

async function loadBackupSchedule() {
  const res = await fetch('/visitor/api/admin/backup/schedule', { headers: headers.value })
  const data = await res.json()
  if (data && Object.keys(data).length > 0) {
    backupSchedule.value = { ...backupSchedule.value, ...data }
  }
}

async function manualBackup() {
  backupLoading.value = true
  try {
    const res = await fetch('/visitor/api/admin/backup', { method: 'POST', headers: headers.value })
    const data = await res.json()
    if (data.success) {
      await loadBackups()
    } else {
      alert(data.error || '备份失败')
    }
  } catch (e) {
    alert('备份请求失败')
  } finally {
    backupLoading.value = false
  }
}


async function deleteBackup(filename) {
  if (!confirm(`确定删除备份文件「${filename}」吗？`)) return
  const res = await fetch(`/visitor/api/admin/backups/${encodeURIComponent(filename)}`, { method: 'DELETE', headers: headers.value })
  const data = await res.json()
  if (data.success) await loadBackups()
  else alert(data.error || '删除失败')
}

async function restoreBackup(filename) {
  if (!confirm(`⚠️ 还原将覆盖当前数据库全部数据！\n\n确定从「${filename}」还原吗？`)) return
  const res = await fetch('/visitor/api/admin/backup/restore', {
    method: 'POST',
    headers: headers.value,
    body: JSON.stringify({ filename })
  })
  const data = await res.json()
  if (data.success) {
    alert('还原成功！数据库已恢复到所选备份的状态。')
  } else {
    alert('还原失败: ' + (data.error || '未知错误'))
  }
}

async function saveBackupSchedule() {
  const res = await fetch('/visitor/api/admin/backup/schedule', {
    method: 'PUT',
    headers: headers.value,
    body: JSON.stringify(backupSchedule.value)
  })
  const data = await res.json()
  if (data.success) alert('备份计划已保存')
  else alert(data.error || '保存失败')
}

function formatSize(bytes) {
  if (!bytes || bytes === 0) return '0 B'
  const units = ['B', 'KB', 'MB', 'GB']
  let i = 0, size = bytes
  while (size >= 1024 && i < units.length - 1) { size /= 1024; i++ }
  return size.toFixed(i === 0 ? 0 : 1) + ' ' + units[i]
}

// 目录选择器
const showDirBrowser = ref(false)
const dirDrives = ref([])
const dirDirs = ref([])
const dirPathParts = ref([])
const dirSelected = ref('')

async function openDirBrowser() {
  showDirBrowser.value = true
  dirPathParts.value = []
  dirSelected.value = backupSchedule.value.backupDir || ''
  const res = await fetch('/visitor/api/admin/backup/drives', { headers: headers.value })
  dirDrives.value = await res.json()
  dirDirs.value = []
}

function closeDirBrowser() {
  showDirBrowser.value = false
  dirDrives.value = []
  dirDirs.value = []
  dirPathParts.value = []
  dirSelected.value = ''
}

async function navigateDir(dirPath) {
  const res = await fetch(`/visitor/api/admin/backup/dir-browser?path=${encodeURIComponent(dirPath)}`, { headers: headers.value })
  const data = await res.json()
  dirDirs.value = data.dirs || []
  dirSelected.value = dirPath

  // 重建面包屑
  const isWin = navigator.platform?.includes('Win') || navigator.userAgent?.includes('Windows')
  const parts = []
  if (isWin) {
    const driveMatch = dirPath.match(/^([a-zA-Z]:\\)/)
    if (driveMatch) {
      parts.push({ name: driveMatch[1], path: driveMatch[1] })
      const rest = dirPath.slice(driveMatch[1].length).split(/[\\/]/).filter(Boolean)
      let cumul = driveMatch[1]
      for (const seg of rest) {
        cumul = cumul + seg + '\\'
        parts.push({ name: seg, path: cumul })
      }
    }
  } else {
    const segs = dirPath.split('/').filter(Boolean)
    let cumul = ''
    for (const seg of segs) {
      cumul += '/' + seg
      parts.push({ name: seg, path: cumul })
    }
    if (!parts.length) parts.push({ name: '/', path: '/' })
  }
  dirPathParts.value = parts
}

function goUpDir() {
  const current = dirSelected.value
  if (!current) return
  if (current.match(/^[a-zA-Z]:\\$/)) {
    // 已在根目录，回到驱动器选择
    dirPathParts.value = []
    dirDirs.value = []
    dirSelected.value = ''
    return
  }
  const parent = pathDirname(current)
  navigateDir(parent)
}

function pathDirname(p) {
  p = p.replace(/\\+$/, '').replace(/\/+$/, '')
  const idx = Math.max(p.lastIndexOf('\\'), p.lastIndexOf('/'))
  if (idx === -1) return p
  return p.slice(0, idx + 1)
}

function confirmDir() {
  if (dirSelected.value) {
    backupSchedule.value.backupDir = dirSelected.value
  }
  closeDirBrowser()
}

// === 快捷回复 ===
async function loadReplyGroups() {
  const res = await fetch('/visitor/api/quick-replies/groups', { headers: headers.value })
  replyGroups.value = await res.json()
  // 首次加载时默认选中第一个分组
  if (replyGroups.value.length > 0 && !currentGroup.value) {
    await selectGroup(replyGroups.value[0])
  }
}

async function selectGroup(g) {
  currentGroup.value = g
  const res = await fetch(`/visitor/api/quick-replies/groups/${g.id}/replies`, { headers: headers.value })
  currentReplies.value = await res.json()
}

async function addGroup() {
  if (!newGroupName.value) return
  const res = await fetch('/visitor/api/quick-replies/groups', {
    method: 'POST',
    headers: headers.value,
    body: JSON.stringify({ name: newGroupName.value })
  })
  if (!res.ok) {
    const err = await res.json().catch(() => ({}))
    alert('创建分组失败: ' + (err.error || res.statusText))
    return
  }
  showAddGroup.value = false
  newGroupName.value = ''
  await loadReplyGroups()
}

async function deleteGroup(g) {
  if (!confirm(`确定要删除分组「${g.name}」及其所有快捷回复吗？`)) return
  const res = await fetch(`/visitor/api/quick-replies/groups/${g.id}`, {
    method: 'DELETE',
    headers: headers.value
  })
  if (!res.ok) {
    alert('删除分组失败')
    return
  }
  if (currentGroup.value?.id === g.id) {
    currentGroup.value = null
    currentReplies.value = []
  }
  await loadReplyGroups()
}

function editReply(r) {
  editReplyForm.value = { id: r.id, title: r.title, content: r.content }
  showEditReply.value = true
}

async function saveEditReply() {
  const { id, title, content } = editReplyForm.value
  if (!title || !content) return
  const res = await fetch(`/visitor/api/quick-replies/${id}`, {
    method: 'PUT',
    headers: headers.value,
    body: JSON.stringify({ title, content })
  })
  if (!res.ok) {
    alert('保存失败')
    return
  }
  showEditReply.value = false
  if (currentGroup.value) await selectGroup(currentGroup.value)
}

async function addReply() {
  if (!newReply.value.title || !newReply.value.content) return
  await fetch('/visitor/api/quick-replies', {
    method: 'POST',
    headers: headers.value,
    body: JSON.stringify(newReply.value)
  })
  showAddReply.value = false
  newReply.value = { groupId: currentGroup.value?.id || null, title: '', content: '' }
  if (currentGroup.value) {
    await selectGroup(currentGroup.value)
  }
  await loadReplyGroups()
}

async function deleteReply(id) {
  if (!confirm('确定要删除该快捷回复吗？')) return
  await fetch(`/visitor/api/quick-replies/${id}`, { method: 'DELETE', headers: headers.value })
  if (currentGroup.value) await selectGroup(currentGroup.value)
  await loadReplyGroups()
}

// === 自动回复 ===
async function loadAutoReplies(type) {
  try {
    const t = type || autoTab.value
    const res = await fetch(`/visitor/api/admin/auto-replies?type=${t}`, { headers: headers.value })
    autoReplies.value = await res.json()
  } catch (e) {
    autoReplies.value = []
  }
}

function editAutoReply(r) {
  editingAuto.value = r
  autoForm.value = { keyword: r.keyword, content: r.content, triggerType: r.trigger_type || 'no_agent' }
  showAddAuto.value = true
}

async function saveAutoReply() {
  const body = { keyword: autoForm.value.keyword, content: autoForm.value.content, triggerType: autoForm.value.triggerType }
  const method = editingAuto.value?.id ? 'PUT' : 'POST'
  const url = editingAuto.value?.id
    ? `/visitor/api/admin/auto-replies/${editingAuto.value.id}`
    : '/visitor/api/admin/auto-replies'
  await fetch(url, {
    method,
    headers: headers.value,
    body: JSON.stringify(body)
  })
  showAddAuto.value = false
  editingAuto.value = null
  autoForm.value = { keyword: '', content: '', triggerType: 'no_agent' }
  await loadAutoReplies()
}

async function deleteAutoReply(r) {
  const label = {no_agent:'自动回复',welcome:'欢迎语',first_msg:'首次留言确认'}[r.trigger_type] || '自动回复'
  if (!confirm(`确定要删除该${label}吗？`)) return
  await fetch(`/visitor/api/admin/auto-replies/${r.id}`, {
    method: 'DELETE',
    headers: headers.value
  })
  await loadAutoReplies()
}

async function toggleAutoReply(id, active) {
  await fetch(`/visitor/api/admin/auto-replies/${id}/toggle`, {
    method: 'PUT',
    headers: headers.value,
    body: JSON.stringify({ isActive: active })
  })
  await loadAutoReplies()
}

// ========== 工作时间配置 ==========
const dayLabels = [
  { name: '一', val: 1 }, { name: '二', val: 2 }, { name: '三', val: 3 },
  { name: '四', val: 4 }, { name: '五', val: 5 }, { name: '六', val: 6 }, { name: '日', val: 7 }
]
const bhConfig = ref({ enabled: false, days: [1,2,3,4,5], startTime: '09:00', endTime: '18:00' })

function toggleBhDay(val) {
  const days = bhConfig.value.days
  const idx = days.indexOf(val)
  if (idx >= 0) days.splice(idx, 1)
  else days.push(val)
}

async function loadBhConfig() {
  try {
    const res = await fetch('/visitor/api/admin/business-hours', { headers: headers.value })
    const data = await res.json()
    if (data && Object.keys(data).length > 0) bhConfig.value = { ...bhConfig.value, ...data }
  } catch {}
}

async function saveBhConfig() {
  const res = await fetch('/visitor/api/admin/business-hours', {
    method: 'PUT',
    headers: headers.value,
    body: JSON.stringify(bhConfig.value)
  })
  const data = await res.json()
  if (data.success) alert('工作时间设置已保存')
  else alert(data.error || '保存失败')
}

// === 技能分组 ===
const skillGroups = ref([])
const allAgents = ref([])
const showEditSkill = ref(false)
const showAssignSkill = ref(false)
const skillForm = ref({ id: null, name: '', description: '', isFallback: false })
const assignSkillGroupId = ref(null)
const assignSkillGroupName = ref('')
const agentSkillIds = ref(new Set())

async function loadSkillGroups() {
  const res = await fetch('/visitor/api/skill-groups', { headers: headers.value })
  skillGroups.value = await res.json()
}

async function loadAllAgents() {
  const res = await fetch('/visitor/api/auth/list?all=true', { headers: headers.value })
  allAgents.value = await res.json()
}

function addSkillGroup() {
  skillForm.value = { id: null, name: '', description: '', isFallback: false }
  showEditSkill.value = true
}

function editSkillGroup(g) {
  skillForm.value = { id: g.id, name: g.name, description: g.description || '', isFallback: g.is_fallback }
  showEditSkill.value = true
}

async function saveSkillGroup() {
  const { id, name, description, isFallback } = skillForm.value
  if (!name) return
  if (id) {
    await fetch(`/visitor/api/skill-groups/${id}`, {
      method: 'PUT',
      headers: headers.value,
      body: JSON.stringify({ name, description, isFallback })
    })
  } else {
    await fetch('/visitor/api/skill-groups', {
      method: 'POST',
      headers: headers.value,
      body: JSON.stringify({ name, description, isFallback })
    })
  }
  showEditSkill.value = false
  await loadSkillGroups()
}

async function deleteSkillGroup(g) {
  if (!confirm(`确定要删除技能组「${g.name}」吗？该操作会同时移除该组下所有客服的技能分配。`)) return
  await fetch(`/visitor/api/skill-groups/${g.id}`, {
    method: 'DELETE',
    headers: headers.value
  })
  await loadSkillGroups()
}

async function manageSkillAgents(g) {
  assignSkillGroupId.value = g.id
  assignSkillGroupName.value = g.name
  await loadAllAgents()
  // 加载该组已有的客服
  const res = await fetch(`/visitor/api/skill-groups/agents/${g.id}`, { headers: headers.value })
  // 注意：这是获取"该技能组下的所有agent"，但实际我们的API是按agent查的
  // 改用查所有客服然后逐个查询他们的技能
  const promises = allAgents.value.map(a =>
    fetch(`/visitor/api/skill-groups/agents/${a.id}`, { headers: headers.value }).then(r => r.json())
  )
  const results = await Promise.all(promises)
  const ids = new Set()
  results.forEach((skills, i) => {
    if (skills.some(s => s.group_id === g.id)) ids.add(allAgents.value[i].id)
  })
  agentSkillIds.value = ids
  showAssignSkill.value = true
}

function finishAssignSkill() {
  showAssignSkill.value = false
  loadSkillGroups()   // 刷新客服数
  loadAgents()        // 刷新所属分组
}

async function toggleAgentSkill(agentId) {
  const newIds = new Set(agentSkillIds.value)
  if (newIds.has(agentId)) {
    // 移除
    const res = await fetch(`/visitor/api/skill-groups/agents`, {
      method: 'GET',
      headers: headers.value
    })
    // 需要找到对应的 agent_skill_id 来删除
    const allSkills = await fetch(`/visitor/api/skill-groups/agents/${agentId}`, { headers: headers.value }).then(r => r.json())
    const toRemove = allSkills.find(s => s.group_id === assignSkillGroupId.value)
    if (toRemove) {
      await fetch(`/visitor/api/skill-groups/agents/${toRemove.agent_skill_id}`, {
        method: 'DELETE',
        headers: headers.value
      })
    }
    newIds.delete(agentId)
  } else {
    // 添加
    await fetch('/visitor/api/skill-groups/agents', {
      method: 'POST',
      headers: headers.value,
      body: JSON.stringify({ agentId, skillGroupId: assignSkillGroupId.value })
    })
    newIds.add(agentId)
  }
  agentSkillIds.value = newIds
}

function statusText(s) {
  return { online: '在线', offline: '离线', busy: '忙碌' }[s] || s
}

function formatDate(d) {
  if (!d) return ''
  return new Date(d).toLocaleDateString('zh-CN')
}
function formatDateTime(d) {
  if (!d) return ''
  return new Date(d).toLocaleString('zh-CN', { month:'2-digit', day:'2-digit', hour:'2-digit', minute:'2-digit' })
}
</script>

<style scoped>
.admin-page {
  height: var(--app-height, 100vh);
  display: flex;
  font-family: -apple-system, "Microsoft YaHei", "PingFang SC", sans-serif;
}
.admin-sidebar {
  width: 300px;
  background: #2c2c2c;
  color: #fff;
  display: flex;
  flex-direction: column;
  flex-shrink: 0;
}
.admin-sidebar h3 {
  padding: 20px 20px 16px;
  font-size: 18px;
  font-weight: 500;
}
.admin-info {
  padding: 0 20px 16px;
  border-bottom: 1px solid #3a3a3a;
  margin-bottom: 8px;
}
.admin-name {
  font-size: 15px;
  font-weight: 500;
  color: #fff;
}
.nav-item {
  display: block;
  padding: 10px 20px;
  cursor: pointer;
  font-size: 14px;
  color: #ccc;
  text-decoration: none;
  transition: all 0.15s;
}
.nav-item:hover { background: #3a3a3a; }
.nav-item.active { background: #07c16033; color: #07c160; border-left: 3px solid #07c160; }
.nav-footer { margin-top: auto; border-top: 1px solid #3a3a3a; padding: 12px 16px; display: flex; align-items: center; gap: 8px; cursor: pointer; color: #aaa; font-size: 14px; transition: all 0.15s; }
.nav-footer:hover { background: #3a3a3a; color: #07c160; }
.nav-footer:hover .back-icon { transform: translateX(-3px); }
.back-icon { transition: transform 0.2s; flex-shrink: 0; }

/* 管理后台版本号 */
.admin-version {
  font-size: 11px;
  color: #888;
  cursor: pointer;
  font-weight: 400;
  margin-left: 4px;
}
.admin-version:hover { color: #07c160; }

/* 版本更新说明弹窗 */
.changelog-box { max-width: 680px !important; width: 90vw !important; max-height: 70vh; display: flex; flex-direction: column; }
.changelog-list { flex: 1; overflow-y: auto; margin: 12px 0; padding-right: 4px; }
.changelog-version { margin-bottom: 16px; }
.changelog-version:last-child { margin-bottom: 0; }
.changelog-version-title { font-size: 14px; font-weight: 600; color: #333; margin-bottom: 8px; padding-bottom: 6px; border-bottom: 1px solid #f0f0f0; }
.changelog-items { list-style: none; padding: 0; margin: 0; }
.changelog-items li { font-size: 13px; color: #555; padding: 4px 0; line-height: 1.5; display: flex; align-items: flex-start; gap: 6px; }
.tag-add, .tag-fix, .tag-opt { display: inline-block; font-size: 10px; padding: 1px 6px; border-radius: 4px; white-space: nowrap; flex-shrink: 0; margin-top: 2px; }
.tag-add { background: #e8f8ef; color: #07c160; }
.tag-fix { background: #fef0f0; color: #e74c3c; }
.tag-opt { background: #e6f1fb; color: #185fa5; }

.admin-main {
  flex: 1;
  padding: 28px 32px;
  overflow-y: auto;
  background: #f5f5f5;
}
.section-header {
  display: flex;
  justify-content: space-between;
  align-items: center;
  margin-bottom: 20px;
}
.section-header h2 { font-size: 20px; color: #333; font-weight: 500; }

.admin-table {
  width: 100%;
  border-collapse: collapse;
  background: #fff;
  border-radius: 8px;
  overflow: hidden;
  font-size: 14px;
}
.admin-table th {
  background: #fafafa;
  padding: 12px 16px;
  text-align: left;
  font-weight: 500;
  color: #666;
  border-bottom: 2px solid #e0e0e0;
  vertical-align: middle;
}
/* 数据看板明细表标题行固定 */
.db-table-wrap .admin-table {
  display: block;
  overflow-y: auto;
  max-height: none;
}
.db-table-wrap .admin-table thead,
.db-table-wrap .admin-table tbody tr {
  display: table;
  width: 100%;
  table-layout: fixed;
}
.db-table-wrap .admin-table thead {
  position: sticky;
  top: 0;
  z-index: 5;
}
.db-table-wrap .admin-table thead th {
  background: #fafafa;
}
.db-table-wrap .admin-table tbody {
  display: block;
  width: 100%;
}
.admin-table td {
  padding: 12px 16px;
  border-bottom: 1px solid #f0f0f0;
  color: #333;
  vertical-align: middle;
}
.reply-content {
  max-width: 300px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.empty-cell {
  text-align: center;
  color: #bbb;
  padding: 32px !important;
}
.status-online { color: #07c160; }
.status-offline { color: #999; }
.status-busy { color: #e6a23c; }
.role-admin { color: #e74c3c; font-weight: 500; }

/* ========== 备份管理 ========== */
.backup-schedule { background: #f8f9fc; border: 1px solid #eee; border-radius: 8px; padding: 14px 18px; margin-bottom: 16px; }
.sch-row { display: flex; align-items: center; gap: 10px; margin-bottom: 8px; font-size: 13px; flex-wrap: wrap; }
.sch-row:last-child { margin-bottom: 0; }
.sch-row label { color: #888; min-width: 60px; }
.sch-row input[type="checkbox"] { width: 16px; height: 16px; }
.sch-row select, .sch-row input[type="time"], .sch-row input[type="number"] { padding: 4px 8px; border: 1px solid #ddd; border-radius: 4px; font-size: 13px; outline: none; }
.sch-row select:focus, .sch-row input:focus { border-color: #07c160; }
.sch-row span { color: #888; }
.sch-hint { color: #999; font-size: 12px; }
.backup-filename { max-width: 180px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.backup-filepath { max-width: 260px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; color: #888; font-size: 12px; }

/* 工作时间设置 */
.bh-section { margin-top: 20px; background: #f8f9fc; border: 1px solid #eee; border-radius: 8px; padding: 16px 18px; }
.bh-row { display: flex; align-items: center; gap: 10px; margin-bottom: 10px; font-size: 13px; flex-wrap: wrap; }
.bh-row:last-child { margin-bottom: 0; }
.bh-label { color: #888; min-width: 80px; }
.bh-days { display: flex; gap: 4px; }
.bh-day { display: inline-flex; align-items: center; justify-content: center; width: 28px; height: 28px; border-radius: 50%; border: 1px solid #ddd; cursor: pointer; font-size: 12px; color: #666; background: #fff; transition: all 0.15s; }
.bh-day.active { background: #07c160; color: #fff; border-color: #07c160; }
.bh-day:hover { border-color: #07c160; }
.restore-btn { border-color: #185fa566; color: #185fa5; }
.restore-btn:hover { background: #e6f1fb; border-color: #185fa5; }
.action-group { display: flex; align-items: center; gap: 4px; margin-left: -34px; }

/* 目录选择器 */
.dir-breadcrumb { display: flex; flex-wrap: wrap; gap: 4px; margin-bottom: 12px; padding: 8px 10px; background: #f8f9fc; border-radius: 6px; font-size: 13px; }
.dir-seg { color: #07c160; cursor: pointer; white-space: nowrap; }
.dir-seg:hover { text-decoration: underline; }
.dir-seg + .dir-seg::before { content: ' / '; color: #ccc; }
.dir-list { max-height: 280px; overflow-y: auto; border: 1px solid #eee; border-radius: 6px; padding: 4px; margin-bottom: 12px; }
.dir-item { display: flex; align-items: center; gap: 8px; padding: 6px 10px; border-radius: 4px; cursor: pointer; font-size: 13px; }
.dir-item:hover { background: #f0f2f5; }
.dir-icon { font-size: 14px; }
.dir-name { color: #333; }
.dir-empty-hint { text-align: center; color: #bbb; padding: 24px; font-size: 13px; }
.dir-selected { font-size: 12px; color: #888; flex: 1; text-align: left; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.role-manager { color: #534AB7; font-weight: 500; }
.role-agent { color: #185fa5; }
.skill-tags { color: #534AB7; font-size: 13px; }
.form-label { font-size: 14px; color: #666; margin-bottom: 6px; }
.role-select {
  width: 100%;
  padding: 8px 10px;
  border: 1px solid #ddd;
  border-radius: 6px;
  font-size: 14px;
  margin-bottom: 10px;
  outline: none;
  box-sizing: border-box;
  background: #fff;
}

/* 数据看板 */
.db-header-sticky {
  position: sticky;
  top: 0;
  z-index: 20;
  background: #fff;
  padding-bottom: 4px;
}
.db-stats {
  display: grid;
  grid-template-columns: repeat(4, 1fr);
  gap: 16px;
  margin-bottom: 20px;
}
.db-stat-card {
  background: #fafafa;
  border-radius: 12px;
  padding: 20px;
  border: 1px solid #f0f0f0;
}
.db-stat-card:first-child .db-stat-value { color: #07c160; }
.db-stat-card:nth-child(4) .db-stat-value { color: #07c160; }
.db-stat-label { font-size: 13px; color: #888; margin-bottom: 8px; }
.db-stat-value { font-size: 28px; font-weight: 700; color: #1a1a1a; }
.db-stat-trend { font-size: 12px; color: #07c160; margin-top: 6px; }
.db-filter {
  display: flex; gap: 12px; margin-bottom: 16px;
}
.db-filter input, .db-filter select {
  padding: 8px 14px; border: 1px solid #e8e8e8; border-radius: 8px; font-size: 13px; outline: none;
}
.db-filter input:focus, .db-filter select:focus { border-color: #07c160; }
.db-table-header {
  display: flex; justify-content: space-between; align-items: center; margin-bottom: 12px;
}
.db-table-header h3 { font-size: 16px; font-weight: 600; color: #333; }
.db-count { font-size: 13px; color: #999; }
.db-tag {
  display: inline-block; padding: 2px 10px; border-radius: 12px; font-size: 12px; font-weight: 500;
}
.db-tag.valid { background: #e8f8ef; color: #07c160; }
.db-tag.invalid { background: #f5f5f5; color: #bbb; }
.db-tag.quality { background: #fff7e6; color: #fa8c16; }
.db-pagination {
  display: flex; justify-content: center; gap: 6px; padding: 24px 0 8px;
}
.db-pagination span {
  display: inline-flex; align-items: center; justify-content: center;
  min-width: 32px; height: 32px; border-radius: 8px; font-size: 13px; color: #888; cursor: pointer; padding: 0 8px;
}
.db-pagination span.active { background: #07c160; color: #fff; }
.db-pagination span:hover:not(.active):not(.disabled) { background: #f0f0f0; }
.db-pagination span.disabled { opacity: 0.4; cursor: default; }

.skill-check-list {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  margin-bottom: 12px;
}
.skill-check-item {
  display: flex;
  align-items: center;
  gap: 4px;
  font-size: 13px;
  padding: 4px 10px;
  border: 1px solid #ddd;
  border-radius: 6px;
  cursor: pointer;
}
.skill-check-item input[type="checkbox"] {
  width: auto !important;
  margin: 0 !important;
  padding: 0 !important;
}
.empty-hint { color: #bbb; font-size: 13px; padding: 8px 0; }

.reply-groups {
  display: flex;
  gap: 8px;
  margin-bottom: 16px;
  flex-wrap: wrap;
}
.group-card {
  padding: 10px 16px;
  border: 1px solid #e0e0e0;
  border-radius: 8px;
  background: #fff;
  cursor: pointer;
  font-size: 13px;
  transition: all 0.15s;
  display: flex;
  align-items: center;
  gap: 6px;
}
.group-card:hover { border-color: #07c160; }
.group-card.active { border-color: #07c160; background: #e8f8ef; }
.group-card.add { border-style: dashed; color: #07c160; }
.group-name { margin-right: 8px; }
.group-count { color: #999; font-size: 11px; }
.group-del {
  background: none;
  border: none;
  color: #ccc;
  cursor: pointer;
  font-size: 12px;
  padding: 0 2px;
  line-height: 1;
  margin-left: auto;
}
.group-del:hover { color: #e74c3c; }

.btn-primary {
  padding: 8px 20px;
  background: #07c160;
  color: #fff;
  border: none;
  border-radius: 6px;
  cursor: pointer;
  font-size: 14px;
}
.btn-primary:hover { background: #06ad56; }
.btn-sm {
  padding: 4px 12px;
  border: 1px solid #ddd;
  background: #fff;
  border-radius: 4px;
  cursor: pointer;
  font-size: 12px;
  margin-right: 4px;
}
.btn-danger-sm {
  padding: 4px 12px;
  border: 1px solid #e74c3c44;
  background: #fff;
  color: #e74c3c;
  border-radius: 4px;
  cursor: pointer;
  font-size: 12px;
  white-space: nowrap;
}
.btn-danger-sm:hover { background: #fcebeb; }

.btn-warn-sm {
  padding: 4px 10px;
  background: #fff3e0;
  border: 1px solid #f0a030;
  color: #ba7517;
  border-radius: 4px;
  cursor: pointer;
  font-size: 12px;
}
.btn-warn-sm:hover { background: #faeeda; }


/* 弹窗 */
.modal {
  position: fixed;
  top: 0; left: 0; right: 0; bottom: 0;
  background: rgba(0,0,0,0.4);
  display: flex;
  justify-content: center;
  align-items: center;
  z-index: 100;
}
.modal-box {
  background: #fff;
  border-radius: 12px;
  padding: 28px;
  width: 400px;
}
.modal-box h4 { margin-bottom: 16px; font-size: 16px; }
.modal-box input, .modal-box select, .modal-box textarea {
  width: 100%;
  padding: 10px 14px;
  border: 1px solid #ddd;
  border-radius: 6px;
  margin-bottom: 12px;
  font-size: 14px;
  outline: none;
  box-sizing: border-box;
}
.modal-box textarea { resize: vertical; min-height: 80px; }
.modal-box input:focus, .modal-box select:focus { border-color: #07c160; }
.modal-actions { display: flex; gap: 8px; justify-content: flex-end; margin-top: 8px; }
.modal-actions button {
  padding: 8px 20px;
  border: 1px solid #ddd;
  border-radius: 6px;
  cursor: pointer;
  font-size: 14px;
  background: #fff;
  color: #333;
}
.modal-actions .btn-primary {
  background: #07c160 !important;
  color: #fff !important;
  border: none !important;
}
.skill-agent-list {
  max-height: 300px;
  overflow-y: auto;
  margin-bottom: 12px;
}
.skill-agent-row {
  display: flex;
  align-items: center;
  gap: 12px;
  padding: 8px 0;
  border-bottom: 1px solid #f0f0f0;
}
.skill-agent-row input[type="checkbox"] {
  width: auto !important;
  margin: 0 !important;
  padding: 0 !important;
  flex-shrink: 0;
}
.skill-agent-row .agent-name {
  min-width: 100px;
  font-weight: 500;
}
.skill-agent-row .agent-username {
  color: #888;
  font-size: 13px;
}
.fallback-label {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-bottom: 12px;
  font-size: 14px;
}
.fallback-label input[type="checkbox"] {
  width: auto !important;
  margin: 0 !important;
  padding: 0 !important;
  flex-shrink: 0;
}
</style>
