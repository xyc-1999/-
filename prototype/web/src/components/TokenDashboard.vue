<script setup>
import { ref, computed, onMounted } from 'vue'
import { api, report } from '../api/client'

const limit = ref(30)
const sessionId = ref('')
const busy = ref(false)
const data = ref(null)
const selectedId = ref('')

const routeLabels = {
  textbook: '教材解答',
  general: '通用解答',
  clarify: '追问澄清',
  greeting: '日常问候',
  handed_off: '转交教师',
  failed: '服务失败',
  cancelled: '已取消',
  running: '执行中',
  queued: '排队中',
}

const sourceLabels = {
  model_usage: 'model_usage（平台真实计量）',
  local_estimate: 'local_estimate（本地估算兜底）',
  mixed: 'mixed（混合计量）',
  none: '无模型调用（规则直返）',
}

const statusLabels = {
  ok: '成功',
  retry: '重试损耗',
  failed: '失败',
}

function fmtNum(n) {
  return Number(n || 0).toLocaleString('zh-CN')
}

function fmtCny(n) {
  const v = Number(n || 0)
  return '¥' + v.toFixed(v >= 0.01 ? 4 : 6)
}

function shortModel(m) {
  if (!m) return '-'
  const parts = String(m).split('/')
  return parts[parts.length - 1]
}

const chartItems = computed(() => {
  if (!data.value?.items?.length) return []
  return [...data.value.items].reverse()
})

const maxBarTokens = computed(() => {
  const vals = chartItems.value.map(x => x.cost_summary?.total_tokens || 0)
  return Math.max(100, ...vals)
})

const maxStageTokens = computed(() => {
  const vals = (data.value?.by_stage || []).map(x => x.total_tokens || 0)
  return Math.max(1, ...vals)
})

const maxModelTokens = computed(() => {
  const vals = (data.value?.by_model || []).map(x => x.total_tokens || 0)
  return Math.max(1, ...vals)
})

const promptShare = computed(() => {
  const ov = data.value?.overview
  if (!ov || !ov.total_tokens) return 0
  return Math.round((ov.total_prompt_tokens / ov.total_tokens) * 100)
})

const activeItem = computed(() => {
  const list = data.value?.items || []
  return list.find(x => x.generation_id === selectedId.value) || list[0] || null
})

async function load() {
  busy.value = true
  try {
    const params = new URLSearchParams({ limit: String(limit.value) })
    if (sessionId.value) params.set('session_id', sessionId.value)
    const res = await api('/admin/agent-logs/tokens/dashboard?' + params.toString())
    data.value = res
    if (res.items?.length) {
      if (!res.items.some(x => x.generation_id === selectedId.value)) {
        selectedId.value = res.items[0].generation_id
      }
    } else {
      selectedId.value = ''
    }
  } catch (err) {
    report(err)
  } finally {
    busy.value = false
  }
}

function chooseSession(id) {
  sessionId.value = sessionId.value === id ? '' : id
  load()
}

onMounted(() => load())
defineExpose({ load })
</script>

<template>
  <section class="tok-board" aria-label="Token 与成本观察仪表盘">
    <div class="row head-row multi">
      <div>
        <h3>Token 与成本观察仪表盘</h3>
        <small v-if="data?.overview">
          生成模型：<b>{{ shortModel(data.overview.configured_chat_model) }}</b> ·
          复核模型：<b>{{ shortModel(data.overview.configured_verifier_model) }}</b> ·
          样本：最近 {{ data.overview.generation_count }} 次问答（{{ data.overview.llm_call_count }} 次模型调用）
        </small>
      </div>
      <div class="row end controls multi">
        <select v-model="sessionId" aria-label="按会话筛选" @change="load">
          <option value="">全部会话（全局观察）</option>
          <option v-for="s in data?.sessions || []" :key="s.session_id" :value="s.session_id">
            会话：{{ (s.title || '未命名').slice(0, 18) }}（{{ s.generation_count }} 轮）
          </option>
        </select>
        <select v-model.number="limit" aria-label="采样条数" @change="load">
          <option :value="20">最近 20 次</option>
          <option :value="30">最近 30 次</option>
          <option :value="50">最近 50 次</option>
          <option :value="100">最近 100 次</option>
        </select>
        <button class="pill" :disabled="busy" @click="load">{{ busy ? '刷新中…' : '刷新数据' }}</button>
      </div>
    </div>

    <!-- 顶部 4 张核心 KPI 卡片 -->
    <div v-if="data?.overview" class="kpi-grid">
      <div class="kpi-card">
        <span class="kpi-label">累计总 Token</span>
        <strong class="kpi-value">{{ fmtNum(data.overview.total_tokens) }}</strong>
        <div class="split-bar" role="img" :aria-label="`Prompt 占比 ${promptShare}%`">
          <span class="seg-prompt" :style="{ width: promptShare + '%' }"></span>
          <span class="seg-answer" :style="{ width: (100 - promptShare) + '%' }"></span>
        </div>
        <div class="kpi-foot">
          <span><i class="dot prompt"></i>Prompt {{ fmtNum(data.overview.total_prompt_tokens) }} ({{ promptShare }}%)</span>
          <span><i class="dot answer"></i>回答 {{ fmtNum(data.overview.total_answer_tokens) }}</span>
        </div>
      </div>

      <div class="kpi-card">
        <span class="kpi-label">单次问答均值 / 峰值</span>
        <strong class="kpi-value">{{ fmtNum(data.overview.avg_tokens_per_generation) }}</strong>
        <div class="kpi-foot">
          <span>单次峰值：<b>{{ fmtNum(data.overview.max_tokens_per_generation) }}</b></span>
          <span :class="{ warn: data.overview.retry_wasted_tokens > 0 }">
            重试损耗：<b>{{ fmtNum(data.overview.retry_wasted_tokens) }}</b>
          </span>
        </div>
      </div>

      <div class="kpi-card">
        <span class="kpi-label">估算累计成本（趋势参考）</span>
        <strong class="kpi-value cost">{{ fmtCny(data.overview.estimated_total_cost_cny) }}</strong>
        <div class="kpi-foot">
          <span>输入 {{ fmtCny(data.overview.estimated_input_cost_cny) }}</span>
          <span>输出 {{ fmtCny(data.overview.estimated_output_cost_cny) }}</span>
        </div>
      </div>

      <div class="kpi-card">
        <span class="kpi-label">计量来源与缓存明细</span>
        <strong class="kpi-value src">
          {{ data.overview.model_usage_calls }} <small>/ {{ data.overview.llm_call_count }} 真实 usage</small>
        </strong>
        <div class="kpi-foot">
          <span>本地估算：{{ data.overview.local_estimate_calls }} 次</span>
          <span>缓存命中：{{ fmtNum(data.overview.cached_tokens) }}</span>
        </div>
      </div>
    </div>

    <!-- 会话快捷胶囊（一键观察同一会话随轮次增加 Prompt Token 膨胀趋势） -->
    <div v-if="data?.sessions?.length" class="session-pills">
      <small>按会话观察多轮上下文膨胀：</small>
      <button
        class="chip"
        :class="{ active: !sessionId }"
        @click="sessionId = ''; load()"
      >全部</button>
      <button
        v-for="s in data.sessions.slice(0, 6)"
        :key="s.session_id"
        class="chip"
        :class="{ active: sessionId === s.session_id }"
        @click="chooseSession(s.session_id)"
      >{{ (s.title || '会话').slice(0, 14) }} · {{ s.generation_count }}轮</button>
    </div>

    <p v-if="!data?.items?.length" class="empty-tip">
      {{ busy ? '正在加载 Token 观测数据…' : '暂无问答记录，请先在学生端发起提问后刷新查看。' }}
    </p>

    <!-- 主视觉工作区：左侧趋势柱状图与阶段分布 + 右侧单次成本摘要面板（Lesson-07 风格） -->
    <div v-else class="board-main">
      <div class="visual-col">
        <!-- 1. 堆叠柱状趋势图 -->
        <div class="sub-panel">
          <div class="row panel-title">
            <strong>逐次问答 Token 消耗趋势（点击柱体查看右侧明细）</strong>
            <small class="end">
              <i class="dot prompt"></i>Prompt　<i class="dot answer"></i>回答　<i class="dot retry"></i>含重试
            </small>
          </div>

          <div class="bar-chart" role="list" aria-label="问答 Token 柱状图">
            <button
              v-for="(item, idx) in chartItems"
              :key="item.generation_id"
              type="button"
              role="listitem"
              class="bar-col"
              :class="{ selected: activeItem?.generation_id === item.generation_id }"
              :title="`#${idx + 1} ${item.question_preview}\nPrompt: ${item.cost_summary.prompt_tokens} | 回答: ${item.cost_summary.answer_tokens} | 总计: ${item.cost_summary.total_tokens}`"
              @click="selectedId = item.generation_id"
            >
              <span class="bar-top-val">{{ item.cost_summary.total_tokens || 0 }}</span>
              <span class="bar-track">
                <i v-if="item.cost_summary.retry_wasted_tokens > 0" class="retry-dot" title="存在重试损耗"></i>
                <span
                  class="bar-seg answer"
                  :style="{ height: Math.max(item.cost_summary.answer_tokens ? 4 : 0, Math.round((item.cost_summary.answer_tokens / maxBarTokens) * 100)) + '%' }"
                ></span>
                <span
                  class="bar-seg prompt"
                  :style="{ height: Math.max(item.cost_summary.prompt_tokens ? 6 : 0, Math.round((item.cost_summary.prompt_tokens / maxBarTokens) * 100)) + '%' }"
                ></span>
              </span>
              <span class="bar-x">
                {{ sessionId ? `T${item.turn_index}` : `#${idx + 1}` }}
              </span>
            </button>
          </div>
        </div>

        <!-- 2. 节点级 & 模型/路径 Token 拆解 -->
        <div class="split-panels">
          <div class="sub-panel">
            <strong>按 Agent 节点阶段消耗分布</strong>
            <div v-if="!data.by_stage.length" class="muted">无模型调用阶段（全部命中规则直返）</div>
            <div v-for="st in data.by_stage" :key="st.stage" class="h-row">
              <div class="row h-meta">
                <span>{{ st.label }} <small>({{ st.calls }}次 · 均 {{ st.avg_duration_ms }}ms)</small></span>
                <b class="end">{{ fmtNum(st.total_tokens) }}</b>
              </div>
              <div class="h-track">
                <span class="h-fill prompt" :style="{ width: Math.round((st.prompt_tokens / maxStageTokens) * 100) + '%' }"></span>
                <span class="h-fill answer" :style="{ width: Math.round((st.answer_tokens / maxStageTokens) * 100) + '%' }"></span>
              </div>
            </div>
          </div>

          <div class="sub-panel">
            <strong>按模型与回答路径对比</strong>
            <div v-for="m in data.by_model" :key="m.model" class="h-row">
              <div class="row h-meta">
                <span>{{ shortModel(m.model) }} <small>({{ m.calls }}次)</small></span>
                <b class="end">{{ fmtNum(m.total_tokens) }} · {{ fmtCny(m.estimated_cost_cny) }}</b>
              </div>
              <div class="h-track">
                <span class="h-fill model" :style="{ width: Math.round((m.total_tokens / maxModelTokens) * 100) + '%' }"></span>
              </div>
            </div>
            <div class="route-compare" v-if="data.by_route.length">
              <small>不同路径单次平均 Token（观察教材分片注入开销）：</small>
              <div class="route-badges">
                <span v-for="r in data.by_route" :key="r.route_path" class="route-tag">
                  {{ routeLabels[r.route_path] || r.route_path }}（{{ r.count }}次）：均 <b>{{ fmtNum(r.avg_total_tokens) }}</b> tok
                </span>
              </div>
            </div>
          </div>
        </div>
      </div>

      <!-- 右侧：单次问答成本摘要面板（对齐 lesson-07 成本摘要卡片并展示节点明细） -->
      <aside v-if="activeItem" class="summary-col" aria-label="单次问答成本摘要">
        <div class="summary-head">
          <div class="row">
            <strong>成本摘要</strong>
            <span class="turn-badge">会话第 {{ activeItem.turn_index }} 轮</span>
            <small class="end">{{ String(activeItem.created_at || '').replace('T', ' ').slice(0, 19) }}</small>
          </div>
          <p class="q-preview" :title="activeItem.question_preview">
            “{{ activeItem.question_preview || '（无文本）' }}”
          </p>
        </div>

        <!-- Lesson-07 风格 6 宫格指标卡 -->
        <div class="six-grid">
          <div class="mini-card">
            <span>路径</span>
            <b>{{ routeLabels[activeItem.cost_summary.route_path] || activeItem.cost_summary.route_path }}</b>
          </div>
          <div class="mini-card">
            <span>模型调用</span>
            <b>{{ activeItem.cost_summary.llm_calls }} 次</b>
          </div>
          <div class="mini-card">
            <span>检索调用</span>
            <b>{{ activeItem.cost_summary.retrieval_attempts ? `${activeItem.cost_summary.retrieval_attempts} 轮` : '跳过检索' }}</b>
          </div>
          <div class="mini-card">
            <span>RAG 命中</span>
            <b>{{ activeItem.cost_summary.rag_hits ? `${activeItem.cost_summary.rag_hits} 个分片` : '未命中' }}</b>
          </div>
          <div class="mini-card highlight">
            <span>总 Token</span>
            <b>{{ fmtNum(activeItem.cost_summary.total_tokens) }}</b>
          </div>
          <div class="mini-card">
            <span>HITL 人工接管</span>
            <b>{{ activeItem.cost_summary.hitl_needed ? '已转交教师' : '不需要' }}</b>
          </div>
        </div>

        <!-- 暖色账单摘要卡 -->
        <div class="cost-box">
          <div class="kv"><span>Prompt token</span><b>{{ fmtNum(activeItem.cost_summary.prompt_tokens) }}</b></div>
          <div class="kv"><span>回答 token</span><b>{{ fmtNum(activeItem.cost_summary.answer_tokens) }}</b></div>
          <div class="kv"><span>最大上下文字符</span><b>{{ fmtNum(activeItem.cost_summary.context_chars) }} 字</b></div>
          <div class="kv"><span>Token 来源</span><b>{{ sourceLabels[activeItem.cost_summary.token_source] || activeItem.cost_summary.token_source }}</b></div>
          <div v-if="activeItem.cost_summary.retry_wasted_tokens > 0" class="kv warn">
            <span>重试损耗 Token</span><b>{{ fmtNum(activeItem.cost_summary.retry_wasted_tokens) }}</b>
          </div>
          <div class="kv">
            <span>估算费用</span>
            <b>
              {{ fmtCny(activeItem.cost_summary.estimated_total_cost_cny) }}
              <small>（输入 {{ fmtCny(activeItem.cost_summary.estimated_input_cost_cny) }} + 输出 {{ fmtCny(activeItem.cost_summary.estimated_output_cost_cny) }}）</small>
            </b>
          </div>
          <p class="note">{{ activeItem.cost_summary.pricing_note }}</p>
        </div>

        <!-- 节点调用瀑布列表 -->
        <div class="call-list">
          <small class="call-title">本次问答各节点调用拆解</small>
          <div v-if="!activeItem.calls.length" class="muted">本次由前置规则直接响应，未消耗大模型 Token。</div>
          <div
            v-for="(c, i) in activeItem.calls"
            :key="i"
            class="call-item"
            :class="{ retry: c.status !== 'ok' }"
          >
            <div class="row call-top">
              <b>{{ i + 1 }}. {{ c.label }}</b>
              <span class="call-badge" :class="c.status">{{ statusLabels[c.status] || c.status }}</span>
              <span class="end"><b>{{ fmtNum(c.total_tokens) }}</b> tok</span>
            </div>
            <div class="row call-sub">
              <span>{{ shortModel(c.model) }} · {{ c.duration_ms }}ms</span>
              <span class="end">输入 {{ c.prompt_tokens }} / 输出 {{ c.answer_tokens }} · {{ fmtCny(c.estimated_total_cost_cny) }}</span>
            </div>
          </div>
        </div>
      </aside>
    </div>
  </section>
</template>

<style scoped>
.tok-board { border: 1px solid #dfd9f7; box-shadow: 0 6px 24px #452e990a; }
.head-row { align-items: flex-start; gap: 12px; margin-bottom: 14px; }
.head-row small { color: #6e6a86; display: block; margin-top: 3px; }
.controls { gap: 8px; }
.controls select { background: #fff; font-size: 13px; padding: 6px 10px; border-radius: 18px; border: 1px solid #dedbe9; }

.kpi-grid { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 12px; margin: 12px 0; }
.kpi-card { border: 1px solid #eceaf4; background: linear-gradient(180deg, #ffffff, #faf9ff); border-radius: 14px; padding: 14px 16px; }
.kpi-label { font-size: 12px; color: #75708d; display: block; }
.kpi-value { font-size: 24px; color: #26233d; display: block; margin: 4px 0 8px; letter-spacing: 0.3px; }
.kpi-value.cost { color: #5b3ad4; }
.kpi-value.src { font-size: 20px; }
.kpi-value small { font-size: 12px; font-weight: normal; color: #787391; }
.kpi-foot { display: flex; justify-content: space-between; gap: 6px; font-size: 12px; color: #6d6985; flex-wrap: wrap; }
.warn { color: #c85a17; }

.split-bar { display: flex; height: 7px; border-radius: 99px; overflow: hidden; background: #edeaf7; margin-bottom: 8px; }
.seg-prompt { background: #694bdf; }
.seg-answer { background: #18a589; }
.dot { display: inline-block; width: 8px; height: 8px; border-radius: 50%; margin-right: 4px; background: #ccc; }
.dot.prompt { background: #694bdf; }
.dot.answer { background: #18a589; }
.dot.retry { background: #e67e22; }

.session-pills { display: flex; align-items: center; gap: 7px; flex-wrap: wrap; margin: 10px 0 14px; }
.chip { font-size: 12px; padding: 4px 11px; border-radius: 16px; border: 1px solid #e3e0ef; background: #f9f8fd; color: #554f74; }
.chip.active { background: #694bdf; color: #fff; border-color: #694bdf; }

.board-main { display: grid; grid-template-columns: minmax(0, 1.38fr) minmax(320px, 1fr); gap: 16px; align-items: start; }
.visual-col { display: flex; flex-direction: column; gap: 14px; min-width: 0; }
.sub-panel { border: 1px solid #eceaf4; border-radius: 14px; padding: 14px 16px; background: #fcfbff; }
.panel-title { margin-bottom: 10px; font-size: 14px; flex-wrap: wrap; }

.bar-chart { display: flex; align-items: flex-end; gap: 6px; height: 186px; padding: 18px 6px 4px; overflow-x: auto; border-bottom: 1px solid #eae7f3; }
.bar-col { flex: 1 0 28px; max-width: 44px; height: 100%; display: flex; flex-direction: column; align-items: center; justify-content: flex-end; padding: 2px 3px; border-radius: 8px; background: transparent; }
.bar-col:hover, .bar-col.selected { background: #efeaff; }
.bar-col.selected { outline: 2px solid #694bdf; }
.bar-top-val { font-size: 10px; color: #6e6988; margin-bottom: 3px; white-space: nowrap; }
.bar-track { position: relative; width: 16px; flex: 1; display: flex; flex-direction: column; justify-content: flex-end; border-radius: 5px 5px 2px 2px; overflow: hidden; background: #f0eef8; }
.bar-seg { width: 100%; transition: height .22s; }
.bar-seg.prompt { background: #694bdf; }
.bar-seg.answer { background: #18a589; }
.retry-dot { position: absolute; top: 2px; right: 2px; width: 6px; height: 6px; border-radius: 50%; background: #e67e22; }
.bar-x { font-size: 11px; color: #746f8e; margin-top: 5px; }

.split-panels { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 12px; }
.h-row { margin-top: 10px; }
.h-meta { font-size: 12px; margin-bottom: 4px; }
.h-meta small { color: #847f9b; }
.h-track { display: flex; height: 8px; background: #edeaf6; border-radius: 99px; overflow: hidden; }
.h-fill.prompt { background: #694bdf; }
.h-fill.answer { background: #18a589; }
.h-fill.model { background: linear-gradient(90deg, #694bdf, #9376ff); }
.route-compare { margin-top: 12px; padding-top: 10px; border-top: 1px dashed #e5e2f0; }
.route-badges { display: flex; flex-wrap: wrap; gap: 6px; margin-top: 6px; }
.route-tag { font-size: 12px; background: #f2effc; color: #4c4373; padding: 3px 9px; border-radius: 8px; }

.summary-col { border: 1px solid #eadfcd; background: #fffdf9; border-radius: 16px; padding: 16px; }
.summary-head .q-preview { margin: 8px 0 12px; font-size: 13px; color: #4a455e; background: #f7f3eb; padding: 7px 10px; border-radius: 9px; }
.turn-badge { font-size: 11px; background: #eee8ff; color: #5c3fd3; padding: 2px 8px; border-radius: 99px; }

.six-grid { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 8px; margin-bottom: 12px; }
.mini-card { border: 1px solid #ece3d5; background: #fff; border-radius: 11px; padding: 9px 12px; }
.mini-card span { display: block; font-size: 12px; color: #7d7365; }
.mini-card b { display: block; font-size: 16px; color: #26221e; margin-top: 2px; }
.mini-card.highlight { border-color: #c9bcfb; background: #f6f3ff; }
.mini-card.highlight b { color: #5838d1; font-size: 19px; }

.cost-box { background: #fbf4e9; border: 1px solid #eddcc4; border-radius: 13px; padding: 12px 14px; margin-bottom: 12px; }
.kv { display: flex; justify-content: space-between; align-items: baseline; gap: 8px; padding: 3px 0; font-size: 13px; color: #5c5246; }
.kv b { color: #241f1a; text-align: right; }
.kv small { font-weight: normal; color: #7a6f61; }
.cost-box .note { margin: 8px 0 0; font-size: 11px; line-height: 1.5; color: #7e7262; border-top: 1px solid #ead9c1; padding-top: 7px; }

.call-list { display: flex; flex-direction: column; gap: 7px; }
.call-title { font-weight: 600; color: #5b5573; }
.call-item { background: #fff; border: 1px solid #ebe8f3; border-radius: 10px; padding: 8px 10px; font-size: 12px; }
.call-item.retry { border-color: #f0c49b; background: #fff9f3; }
.call-sub { color: #75708c; margin-top: 3px; font-size: 11px; }
.call-badge { font-size: 11px; padding: 1px 7px; border-radius: 99px; background: #e8f8f3; color: #13856d; }
.call-badge.retry, .call-badge.failed { background: #fdeee0; color: #c05611; }
.muted, .empty-tip { font-size: 13px; color: #7c7794; padding: 8px 0; }

@media (max-width: 980px) {
  .kpi-grid { grid-template-columns: repeat(2, minmax(0, 1fr)); }
  .board-main, .split-panels { grid-template-columns: 1fr; }
}
@media (max-width: 560px) {
  .kpi-grid { grid-template-columns: 1fr; }
}
</style>
