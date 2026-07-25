# ===================== AI 功能 =====================
import re
import json
import difflib
import requests
from datetime import datetime, timedelta
from flask import Blueprint, request, jsonify, g

from .db import get_db_connection, get_ai_config, clear_ai_config_cache, op_log, build_data_perm_where
from .auth import login_required, require_permission, super_admin_required

ai_bp = Blueprint('ai', __name__)

# ===================== AI配置管理（仅超级管理员） =====================
@ai_bp.route('/api/admin/ai_config', methods=['GET'])
@login_required
@super_admin_required
def get_ai_config_api():
    cfg = get_ai_config()
    key_raw = cfg["key"]
    if key_raw and len(key_raw) > 8:
        masked = key_raw[:4] + "****" + key_raw[-4:]
    elif key_raw:
        masked = key_raw[:2] + "****" + key_raw[-2:]
    else:
        masked = ""
    return jsonify({
        "status": "success",
        "url": cfg["url"],
        "key": masked,
        "key_exists": bool(cfg["key"]),
        "model": cfg["model"]
    })

@ai_bp.route('/api/admin/ai_config', methods=['POST'])
@login_required
@super_admin_required
def set_ai_config_api():
    data = request.json
    url = data.get("url", "").strip()
    key = data.get("key", "").strip()
    model = data.get("model", "").strip()
    if not url or not model:
        return jsonify({"status": "error", "msg": "API地址和模型名称不能为空"})
    with get_db_connection() as conn:
        conn.execute(
            "INSERT INTO sys_config (key, value) VALUES (%s, %s) ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value",
            ("ai_api_url", url)
        )
        if key:
            conn.execute(
                "INSERT INTO sys_config (key, value) VALUES (%s, %s) ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value",
                ("ai_api_key", key)
            )
        conn.execute(
            "INSERT INTO sys_config (key, value) VALUES (%s, %s) ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value",
            ("ai_model", model)
        )
        conn.commit()
    clear_ai_config_cache()
    op_log(f"AI配置已更新：URL={url}, Model={model}")
    return jsonify({"status": "success", "msg": "AI配置已保存"})

@ai_bp.route('/api/admin/ai_config/test', methods=['POST'])
@login_required
@super_admin_required
def test_ai_config_api():
    """测试AI连接：先保存配置→再从数据库读取测试，并校验返回体是合法JSON"""
    data = request.json or {}
    url = data.get("url", "").strip()
    key = data.get("key", "").strip()
    model = data.get("model", "").strip()

    # 先保存到数据库
    if url and model:
        with get_db_connection() as conn:
            conn.execute(
                "INSERT INTO sys_config (key, value) VALUES (%s, %s) ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value",
                ("ai_api_url", url)
            )
            if key:
                conn.execute(
                    "INSERT INTO sys_config (key, value) VALUES (%s, %s) ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value",
                    ("ai_api_key", key)
                )
            conn.execute(
                "INSERT INTO sys_config (key, value) VALUES (%s, %s) ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value",
                ("ai_model", model)
            )
            conn.commit()
        clear_ai_config_cache()

    # 从数据库读取配置
    cfg = get_ai_config()
    url = cfg["url"]
    key = cfg["key"]
    model = cfg["model"]

    if not url or not model:
        return jsonify({"status": "error", "msg": "API地址和模型名称不能为空"})
    if not key:
        return jsonify({"status": "error", "msg": "API Key 未配置，无法测试"})

    try:
        payload = {
            "model": model,
            "messages": [
                {"role": "user", "content": "回复OK即可"}
            ],
            "temperature": 0.1,
            "max_tokens": 10
        }
        headers = {
            "Authorization": f"Bearer {key}",
            "Content-Type": "application/json"
        }
        resp = requests.post(url, json=payload, headers=headers, timeout=10)

        try:
            result = resp.json()
        except Exception:
            preview = resp.text[:200]
            op_log(f"AI连接测试失败：URL={url} 返回非JSON内容（可能是网页），前200字符: {preview}")
            return jsonify({
                "status": "error",
                "msg": f"❌ API 返回的不是 JSON 格式，请检查 API 地址是否正确\n返回内容预览：{preview}"
            })

        try:
            content = result["choices"][0]["message"]["content"]
            op_log(f"AI连接测试成功：URL={url}, Model={model}")
            return jsonify({"status": "success", "msg": "✅ 连接成功！API 正常响应（配置已保存）"})
        except (KeyError, IndexError, TypeError):
            preview = json.dumps(result, ensure_ascii=False)[:200]
            op_log(f"AI连接测试失败：URL={url} 返回JSON结构不匹配，内容: {preview}")
            return jsonify({
                "status": "error",
                "msg": f"❌ API 返回格式异常，未找到 choices[0].message.content\n返回内容预览：{preview}"
            })

    except requests.Timeout:
        return jsonify({"status": "error", "msg": "⏱️ 请求超时，请检查 API 地址和网络"})
    except requests.ConnectionError:
        return jsonify({"status": "error", "msg": "🔌 无法连接，请检查 API 地址是否正确"})
    except Exception as e:
        return jsonify({"status": "error", "msg": f"❌ {str(e)[:100]}"})

# ===================== 语义搜索（AI问答） =====================
_ai_answer_cache = {}
_AI_CACHE_TTL = 1800  # 30分钟

@ai_bp.route('/api/semantic_search', methods=['POST'])
@login_required
@require_permission("ai.use")
def semantic_search():
    data = request.json
    query = data.get("keyword", "").strip()
    if not query:
        return jsonify({"records": [], "answer": "", "total": 0})

    with get_db_connection() as conn:
        # 分词搜索
        raw_words = re.split(r'[\s,，。、；：！？\t\n]+', query)
        words = []
        for w in raw_words:
            w = w.strip()
            if len(w) >= 2:
                words.append(w)
            if len(w) > 2:
                for i in range(len(w) - 1):
                    kw = w[i:i+2]
                    if kw not in words and len(kw) >= 2:
                        words.append(kw)
            if len(w) > 4:
                for i in range(len(w) - 2):
                    kw = w[i:i+3]
                    if kw not in words and len(kw) >= 3:
                        words.append(kw)
        if not words:
            words = [query]
        seen = set()
        words = [x for x in words if not (x in seen or seen.add(x))]

        conditions = []
        params = []
        for w in words:
            esc = w.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
            conditions.append("(question LIKE %s ESCAPE '\\' OR solution LIKE %s ESCAPE '\\' OR remark LIKE %s ESCAPE '\\' OR proposer LIKE %s ESCAPE '\\')")
            params.extend([f"%{esc}%"] * 4)

        # 数据权限过滤
        base_where = " WHERE recycle_status='正常' AND ({})".format(" OR ".join(conditions))
        dp_where, dp_params = build_data_perm_where(conn, g.user["username"], base_where, params)

        sql = "SELECT id, category, question, solution, remark, record_time, submitter, proposer, is_important FROM operation_records" + dp_where
        rows = conn.execute(sql, dp_params).fetchall()
        candidates = [dict(r) for r in rows]

        # 按相似度排序：标题权重0.6 + 核心内容权重0.4，加权综合评分
        for c in candidates:
            title = (c['question'] or '').strip()
            content = ((c['solution'] or '') + ' ' + (c['remark'] or '')).strip()
            title_score = difflib.SequenceMatcher(None, query, title).ratio() if title else 0
            content_score = difflib.SequenceMatcher(None, query, content).ratio() if content else 0
            c['_score'] = title_score * 0.6 + content_score * 0.4
        candidates.sort(key=lambda c: c['_score'], reverse=True)

        # 也保留记录列表给前端展示（按相似度排序）
        records_for_display = [{k: v for k, v in c.items() if k != '_score'} for c in candidates]

        if not candidates:
            return jsonify({"records": [], "answer": "", "total": 0})

        # AI 问答（带30分钟缓存）
        global _ai_answer_cache
        now_ts = datetime.now().timestamp()
        cache_key = query.strip().lower()
        ai_answer = ""
        if cache_key in _ai_answer_cache:
            cached = _ai_answer_cache[cache_key]
            if (now_ts - cached["time"]) < _AI_CACHE_TTL:
                ai_answer = cached["answer"]

        ai_cfg = get_ai_config()
        if not ai_answer and ai_cfg.get("key"):
            try:
                candidate_text = ""
                for i, c in enumerate(candidates[:5]):
                    question = (c['question'] or '').strip()
                    solution = (c['solution'] or '').replace('\n', ' ')[:100]
                    proposer = (c['proposer'] or '').strip()
                    info = f"[{i+1}] Q:{question} | 提出人:{proposer if proposer else '未知'} | S:{solution}"
                    candidate_text += info + "\n"

                system_prompt = "你是一个知识库问答助手。根据下列记录回答用户问题，120字内，无相关信息则如实说没找到。"
                user_prompt = f"问题：{query}\n\n知识库：\n{candidate_text}"

                payload = {
                    "model": ai_cfg["model"],
                    "messages": [
                        {"role": "system", "content": system_prompt},
                        {"role": "user", "content": user_prompt}
                    ],
                    "temperature": 0.1,
                    "max_tokens": 2048
                }
                headers = {
                    "Authorization": f"Bearer {ai_cfg['key']}",
                    "Content-Type": "application/json"
                }
                resp = requests.post(ai_cfg["url"], json=payload, headers=headers, timeout=30)
                resp.raise_for_status()
                msg = resp.json()["choices"][0]["message"]
                ai_answer = (msg.get("content") or msg.get("reasoning_content") or "").strip()
                # 写缓存
                _ai_answer_cache[cache_key] = {"answer": ai_answer, "time": now_ts}
            except requests.Timeout:
                op_log(f"AI问答超时: URL={get_ai_config()['url']}")
            except requests.RequestException as e:
                resp_body = ""
                if e.response is not None:
                    resp_body = e.response.text[:200]
                op_log(f"AI问答失败: {str(e)[:100]}，响应: {resp_body}")
            except Exception as e:
                op_log(f"AI问答异常: {str(e)}")

        return jsonify({"records": records_for_display, "answer": ai_answer, "total": len(candidates)})

# ===================== AI智能解析 =====================
@ai_bp.route('/api/ai_parse', methods=['POST'])
@login_required
@require_permission("ai.use")
def ai_parse():
    data = request.json
    text = data.get("text", "").strip()
    if not text:
        return jsonify({"status": "error", "msg": "请输入要解析的文本"})

    # 读取系统全部分类列表
    with get_db_connection() as conn:
        rows = conn.execute("SELECT name FROM category_config ORDER BY id").fetchall()
    categories = [r["name"] for r in rows]

    system_prompt = f"""你是一个运维知识库信息提取助手。严格按以下规则从用户输入的杂乱文本中提取信息：

【任务】
提取4个固定字段：知识分类、提出人、标题、核心内容

【分类规则 - 重要】
必须从以下系统分类列表中选最匹配的一项，严禁自行创造新分类：
{json.dumps(categories, ensure_ascii=False)}

【字段要求】
1. 知识分类：从上方的系统分类列表中选最匹配的一项
2. 提出人：提取文本中提到的人名或账号（如报修人、申请人、当事人、客户等）；如果文本中没有提及任何人名，返回空字符串
3. 标题：一句话概括核心问题/主题，简洁明了，不超过50字
4. 核心内容：提取关键的技术处理过程、解决方法或详细说明，保留重要细节

【输出格式】
只返回以下纯JSON，不要任何多余文字、不要markdown标记：
{{"knowledge_category": "分类名", "creator": "人名或空字符串", "title": "标题", "content": "核心内容"}}"""

    user_prompt = f"请解析以下文本：\n{text}"

    ai_cfg = get_ai_config()
    if not ai_cfg["key"]:
        return jsonify({"status": "error", "msg": "AI功能未配置，请联系管理员在「AI配置」中设置API Key"})
    try:
        payload = {
            "model": ai_cfg["model"],
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt}
            ],
            "temperature": 0.1,
            "max_tokens": 4096
        }
        headers = {
            "Authorization": f"Bearer {ai_cfg['key']}",
            "Content-Type": "application/json"
        }
        resp = requests.post(ai_cfg["url"], json=payload, headers=headers, timeout=60)
        resp.raise_for_status()
        result = resp.json()
        ai_text = result["choices"][0]["message"]["content"].strip()
        ai_text = ai_text.replace("```json", "").replace("```", "").strip()

        # 尝试解析JSON，如果截断则自动修复
        parsed = None
        if not parsed:
            try:
                parsed = json.loads(ai_text)
            except json.JSONDecodeError:
                # 尝试修复截断的JSON：补全末尾引号和花括号
                fixed = ai_text.rstrip()
                # 如果以双引号结尾但未闭合，加一个双引号
                if fixed.count('"') % 2 != 0:
                    fixed += '"'
                # 补全花括号
                open_braces = fixed.count('{')
                close_braces = fixed.count('}')
                fixed += "}" * (open_braces - close_braces)
                try:
                    parsed = json.loads(fixed)
                    op_log(f"AI返回JSON截断已自动修复，补全了{open_braces - close_braces}个花括号")
                except json.JSONDecodeError:
                    # 更激进的修复：仅提取最后一个完整字段
                    import re as _re
                    m = _re.search(r'\{.*\}', ai_text, _re.DOTALL)
                    if m:
                        try:
                            parsed = json.loads(m.group())
                        except json.JSONDecodeError:
                            pass
        if not parsed:
            raise json.JSONDecodeError("无法解析AI返回的JSON", ai_text, 0)
    except requests.Timeout:
        op_log("AI解析接口请求超时")
        return jsonify({"status": "error", "msg": "AI接口请求超时，请稍后重试"})
    except requests.RequestException as e:
        resp_body = ""
        if e.response is not None:
            resp_body = e.response.text[:200]
        op_log(f"AI接口调用失败: {str(e)[:100]}，响应: {resp_body}")
        return jsonify({"status": "error", "msg": f"AI接口调用失败，请检查API配置或网络后重试"})
    except (json.JSONDecodeError, KeyError, IndexError) as e:
        op_log(f"AI返回格式异常: {str(e)}，原始返回: {ai_text if 'ai_text' in locals() else 'N/A'}")
        return jsonify({"status": "error", "msg": "AI返回格式异常，请重试"})
    except Exception as e:
        op_log(f"AI解析异常: {str(e)}")
        return jsonify({"status": "error", "msg": f"解析异常：{str(e)}"})

    category = parsed.get("knowledge_category", "").strip()
    creator = parsed.get("creator", "").strip()
    title = parsed.get("title", "").strip()
    content = parsed.get("content", "").strip()

    if not category or category not in categories:
        op_log(f"AI返回分类「{category}」不在系统列表中，兜底为「默认分类」")
        category = "默认分类"

    if not creator:
        from flask import g
        creator = g.user["username"]

    if len(title) > 100:
        title = title[:97] + "..."

    op_log(f"AI解析成功：分类={category}，创建人={creator}，标题={title[:30]}...")
    return jsonify({
        "status": "success",
        "data": {
            "category": category,
            "proposer": creator,
            "question": title,
            "solution": content
        }
    })
