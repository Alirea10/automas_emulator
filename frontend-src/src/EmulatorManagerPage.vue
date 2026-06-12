<script setup lang="ts">
import { computed, h, onMounted, onUnmounted, reactive, ref } from 'vue'
import { message, theme as antdThemeApi } from 'ant-design-vue'

type ApiResult = {
  code?: number
  status?: string
  message?: string
  [key: string]: unknown
}

type EmulatorIndexItem = {
  uid: string
  type?: string
}

type EmulatorConfig = {
  Info?: {
    Name?: string
    Type?: string
    Path?: string
    MaxWaitTime?: number
    BossKey?: string
  }
  [key: string]: unknown
}

type EmulatorEditData = {
  name: string
  type: string
  path: string
  max_wait_time: number
  boss_keys: string[]
}

type SearchResult = {
  name: string
  type: string
  path: string
}

type DeviceInfo = {
  status: number
  title?: string
  adb_address?: string
  [key: string]: unknown
}

const logger =
  window.electronAPI?.getLogger?.('emulator 插件页面') ?? {
    info: console.info,
    warn: console.warn,
    error: console.error,
  }

const STORAGE_KEY = 'plugin_emulator_active_key'
const POLLING_INTERVAL = 5000

const emulatorTypeOptions = [
  { value: 'general', label: '通用模拟器' },
  { value: 'mumu', label: 'MuMu 模拟器' },
  { value: 'ldplayer', label: '雷电模拟器' },
]

const deviceStatusMap: Record<number, { text: string; color: string }> = {
  0: { text: '在线', color: 'success' },
  1: { text: '离线', color: 'default' },
  2: { text: '启动中', color: 'processing' },
  3: { text: '关闭中', color: 'warning' },
  4: { text: '错误', color: 'error' },
  5: { text: '未找到', color: 'error' },
  10: { text: '未知', color: 'default' },
}

const loading = ref(false)
const searching = ref(false)
const showSearchModal = ref(false)
const activeKey = ref(localStorage.getItem(STORAGE_KEY) || '')
const emulatorIndex = ref<EmulatorIndexItem[]>([])
const emulatorData = ref<Record<string, EmulatorConfig>>({})
const devicesData = ref<Record<string, Record<string, DeviceInfo>>>({})
const searchResults = ref<SearchResult[]>([])
const savingMap = reactive<Record<string, boolean>>({})
const loadingDevices = ref(new Set<string>())
const operatingDevices = ref(new Set<string>())
const editingDataMap = reactive<Record<string, EmulatorEditData>>({})
const bossKeyInputMap = reactive<Record<string, string>>({})
const recordingBossKey = ref('')
const recordedKeys = ref(new Set<string>())
const isDarkTheme = ref(false)
const primaryColor = ref('#1677ff')

let pollingTimer: ReturnType<typeof setInterval> | null = null
let themeObserver: MutationObserver | null = null

const activeEmulator = computed(() => {
  return emulatorIndex.value.find(item => item.uid === activeKey.value) || emulatorIndex.value[0]
})

const activeDevices = computed(() => {
  if (!activeEmulator.value) {
    return []
  }
  return Object.entries(devicesData.value[activeEmulator.value.uid] || {}).map(([index, device]) => ({
    key: index,
    index,
    ...device,
  }))
})

const antdTheme = computed(() => ({
  algorithm: isDarkTheme.value ? antdThemeApi.darkAlgorithm : antdThemeApi.defaultAlgorithm,
  token: {
    colorPrimary: primaryColor.value,
  },
}))

function syncThemeFromHost(): void {
  const root = document.documentElement
  const styles = window.getComputedStyle(root)
  const hostPrimaryColor = styles.getPropertyValue('--ant-color-primary').trim()
  isDarkTheme.value = root.classList.contains('dark')
  primaryColor.value = hostPrimaryColor || '#1677ff'
}

async function callPlugin<T extends ApiResult>(path: string, payload?: unknown): Promise<T> {
  if (!window.pluginAPI?.call) {
    throw new Error('插件前端 API 不可用')
  }
  const result = (await window.pluginAPI.call(path, payload)) as T
  if (result.code && result.code !== 200) {
    throw new Error(result.message || '插件接口调用失败')
  }
  return result
}

function parseBossKeys(raw: string | undefined): string[] {
  if (!raw) {
    return []
  }
  try {
    const value = JSON.parse(raw)
    return Array.isArray(value) ? value.map(item => String(item)) : []
  } catch (error) {
    void logger.warn(`BossKey 解析失败: ${error instanceof Error ? error.message : String(error)}`)
    return []
  }
}

function ensureEditData(uid: string): EmulatorEditData {
  if (!editingDataMap[uid]) {
    const info = emulatorData.value[uid]?.Info || {}
    const bossKeys = parseBossKeys(info.BossKey)
    editingDataMap[uid] = {
      name: info.Name || '',
      type: info.Type || 'general',
      path: info.Path || '',
      max_wait_time: Number(info.MaxWaitTime || 60),
      boss_keys: bossKeys,
    }
    bossKeyInputMap[uid] = bossKeys[0] || ''
  }
  return editingDataMap[uid]
}

function syncEditData(uid: string): void {
  const info = emulatorData.value[uid]?.Info || {}
  const bossKeys = parseBossKeys(info.BossKey)
  editingDataMap[uid] = {
    name: info.Name || '',
    type: info.Type || 'general',
    path: info.Path || '',
    max_wait_time: Number(info.MaxWaitTime || 60),
    boss_keys: bossKeys,
  }
  bossKeyInputMap[uid] = bossKeys[0] || ''
}

function setLoadingDevice(uid: string, loadingState: boolean): void {
  const next = new Set(loadingDevices.value)
  if (loadingState) {
    next.add(uid)
  } else {
    next.delete(uid)
  }
  loadingDevices.value = next
}

function setOperatingDevice(key: string, operating: boolean): void {
  const next = new Set(operatingDevices.value)
  if (operating) {
    next.add(key)
  } else {
    next.delete(key)
  }
  operatingDevices.value = next
}

function saveActiveKey(uid: string): void {
  activeKey.value = uid
  if (uid) {
    localStorage.setItem(STORAGE_KEY, uid)
  } else {
    localStorage.removeItem(STORAGE_KEY)
  }
}

function deviceStatus(status: unknown): { text: string; color: string } {
  return deviceStatusMap[Number(status)] || deviceStatusMap[10]
}

function canStartDevice(status: unknown): boolean {
  return [1, 4, 5, 10].includes(Number(status))
}

function canStopDevice(status: unknown): boolean {
  return [0, 2].includes(Number(status))
}

async function loadEmulators(preferredUid?: string): Promise<void> {
  loading.value = true
  try {
    const response = await callPlugin<ApiResult & { index?: EmulatorIndexItem[]; data?: Record<string, EmulatorConfig> }>(
      'emulator/get',
      { emulatorId: null },
    )
    emulatorIndex.value = response.index || []
    emulatorData.value = response.data || {}
    for (const item of emulatorIndex.value) {
      syncEditData(item.uid)
    }

    const validPreferred = preferredUid && emulatorIndex.value.some(item => item.uid === preferredUid)
    const validCurrent = activeKey.value && emulatorIndex.value.some(item => item.uid === activeKey.value)
    const nextActive = validPreferred
      ? preferredUid
      : validCurrent
        ? activeKey.value
        : emulatorIndex.value[0]?.uid || ''
    saveActiveKey(nextActive)
    if (nextActive) {
      await loadDevices(nextActive)
    }
  } catch (error) {
    const text = error instanceof Error ? error.message : String(error)
    void logger.error(`加载模拟器配置失败: ${text}`)
    message.error(text || '加载模拟器配置失败')
  } finally {
    loading.value = false
  }
}

async function refreshEmulator(uid: string): Promise<void> {
  const response = await callPlugin<ApiResult & { index?: EmulatorIndexItem[]; data?: Record<string, EmulatorConfig> }>(
    'emulator/get',
    { emulatorId: uid },
  )
  if (response.data?.[uid]) {
    emulatorData.value[uid] = response.data[uid]
    syncEditData(uid)
  }
  if (response.index?.[0]) {
    const target = emulatorIndex.value.find(item => item.uid === uid)
    if (target) {
      target.type = response.index[0].type
    }
  }
}

async function addEmulator(): Promise<void> {
  try {
    const response = await callPlugin<ApiResult & { emulatorId?: string }>('emulator/add', {})
    await loadEmulators(response.emulatorId)
  } catch (error) {
    message.error(error instanceof Error ? error.message : '添加模拟器失败')
  }
}

async function deleteEmulator(uid: string): Promise<void> {
  try {
    await callPlugin('emulator/delete', { emulatorId: uid })
    const currentIndex = emulatorIndex.value.findIndex(item => item.uid === uid)
    const nextUid =
      emulatorIndex.value[currentIndex + 1]?.uid ||
      emulatorIndex.value[currentIndex - 1]?.uid ||
      ''
    await loadEmulators(nextUid)
  } catch (error) {
    message.error(error instanceof Error ? error.message : '删除模拟器失败')
  }
}

async function saveChange(uid: string, key: keyof EmulatorEditData): Promise<void> {
  const data = ensureEditData(uid)
  savingMap[uid] = true
  try {
    const payload =
      key === 'name'
        ? { Info: { Name: data.name } }
        : key === 'type'
          ? { Info: { Type: data.type } }
          : key === 'path'
            ? { Info: { Path: data.path } }
            : key === 'max_wait_time'
              ? { Info: { MaxWaitTime: data.max_wait_time } }
              : { Info: { BossKey: JSON.stringify(data.boss_keys) } }

    await callPlugin('emulator/update', { emulatorId: uid, data: payload })
    await refreshEmulator(uid)
  } catch (error) {
    message.error(error instanceof Error ? error.message : '保存配置失败')
  } finally {
    savingMap[uid] = false
  }
}

async function selectEmulatorPath(uid: string): Promise<void> {
  if (!window.electronAPI?.selectFile) {
    message.error('文件选择功能不可用')
    return
  }
  const selected = await window.electronAPI.selectFile([{ name: '所有文件', extensions: ['*'] }])
  if (!selected?.[0]) {
    return
  }
  ensureEditData(uid).path = selected[0]
  await saveChange(uid, 'path')
}

async function searchInstalled(): Promise<void> {
  searching.value = true
  try {
    const response = await callPlugin<ApiResult & { emulators?: SearchResult[] }>('emulator/search', {})
    searchResults.value = response.emulators || []
    showSearchModal.value = true
    if (searchResults.value.length === 0) {
      message.info('未找到已安装的模拟器')
    }
  } catch (error) {
    message.error(error instanceof Error ? error.message : '搜索模拟器失败')
  } finally {
    searching.value = false
  }
}

async function importSearchResult(result: SearchResult): Promise<void> {
  try {
    const response = await callPlugin<ApiResult & { emulatorId?: string }>('emulator/add', {})
    if (!response.emulatorId) {
      throw new Error('新模拟器 ID 为空')
    }
    await callPlugin('emulator/update', {
      emulatorId: response.emulatorId,
      data: {
        Info: {
          Name: result.name,
          Type: result.type,
          Path: result.path,
          MaxWaitTime: 60,
          BossKey: JSON.stringify([]),
        },
      },
    })
    showSearchModal.value = false
    await loadEmulators(response.emulatorId)
  } catch (error) {
    message.error(error instanceof Error ? error.message : '导入模拟器失败')
  }
}

async function loadDevices(uid: string): Promise<void> {
  if (!uid) {
    return
  }
  setLoadingDevice(uid, true)
  try {
    const response = await callPlugin<ApiResult & { data?: Record<string, Record<string, DeviceInfo>> }>(
      'emulator/status',
      { emulatorId: uid },
    )
    devicesData.value[uid] = response.data?.[uid] || {}
  } catch (error) {
    void logger.warn(`加载设备状态失败: ${error instanceof Error ? error.message : String(error)}`)
  } finally {
    setLoadingDevice(uid, false)
  }
}

async function operateEmulator(uid: string, index: string, operate: 'open' | 'close' | 'show'): Promise<void> {
  const key = `${operate}:${uid}:${index}`
  setOperatingDevice(key, true)
  try {
    await callPlugin('emulator/operate', { emulatorId: uid, index, operate })
    if (operate !== 'show') {
      await loadDevices(uid)
    }
  } catch (error) {
    message.error(error instanceof Error ? error.message : '模拟器操作失败')
  } finally {
    setOperatingDevice(key, false)
  }
}

function startPolling(): void {
  stopPolling()
  pollingTimer = setInterval(() => {
    if (activeKey.value) {
      void loadDevices(activeKey.value)
    }
  }, POLLING_INTERVAL)
}

function stopPolling(): void {
  if (pollingTimer) {
    clearInterval(pollingTimer)
    pollingTimer = null
  }
}

async function onTabChange(uid: string): Promise<void> {
  saveActiveKey(uid)
  await loadDevices(uid)
}

function startRecordBossKey(uid: string): void {
  recordingBossKey.value = uid
  recordedKeys.value = new Set()
  bossKeyInputMap[uid] = ''
  message.info('请按下快捷键组合')
}

function stopRecordBossKey(): void {
  recordingBossKey.value = ''
  recordedKeys.value = new Set()
}

function handleKeyDown(event: KeyboardEvent): void {
  if (!recordingBossKey.value) {
    return
  }
  event.preventDefault()
  event.stopPropagation()

  const keys: string[] = []
  if (event.ctrlKey) keys.push('Ctrl')
  if (event.shiftKey) keys.push('Shift')
  if (event.altKey) keys.push('Alt')
  if (event.metaKey) keys.push('Meta')
  if (!['Control', 'Shift', 'Alt', 'Meta'].includes(event.key)) {
    keys.push(event.key.length === 1 ? event.key.toUpperCase() : event.key)
  }
  recordedKeys.value = new Set(keys)
}

async function handleKeyUp(event: KeyboardEvent): Promise<void> {
  if (!recordingBossKey.value || recordedKeys.value.size === 0) {
    return
  }
  event.preventDefault()
  event.stopPropagation()

  const uid = recordingBossKey.value
  const combo = Array.from(recordedKeys.value).join('+')
  const data = ensureEditData(uid)
  data.boss_keys = [combo]
  bossKeyInputMap[uid] = combo
  stopRecordBossKey()
  await saveChange(uid, 'boss_keys')
}

async function setBossKeyFromInput(uid: string): Promise<void> {
  if (recordingBossKey.value === uid) {
    return
  }
  const value = (bossKeyInputMap[uid] || '').trim()
  ensureEditData(uid).boss_keys = value ? [value] : []
  await saveChange(uid, 'boss_keys')
}

function updateBossKeyInput(uid: string): void {
  const value = (bossKeyInputMap[uid] || '').trim()
  ensureEditData(uid).boss_keys = value ? [value] : []
}

onMounted(async () => {
  syncThemeFromHost()
  themeObserver = new MutationObserver(syncThemeFromHost)
  themeObserver.observe(document.documentElement, {
    attributes: true,
    attributeFilter: ['class', 'style'],
  })
  document.addEventListener('keydown', handleKeyDown)
  document.addEventListener('keyup', handleKeyUp)
  await loadEmulators()
  startPolling()
})

onUnmounted(() => {
  themeObserver?.disconnect()
  themeObserver = null
  document.removeEventListener('keydown', handleKeyDown)
  document.removeEventListener('keyup', handleKeyUp)
  stopPolling()
})
</script>

<template>
  <a-config-provider :theme="antdTheme">
    <section class="emulator-page" :class="{ 'is-dark': isDarkTheme }">
    <header class="page-header">
      <h1>模拟器管理</h1>
      <a-space>
        <a-button :loading="searching" @click="searchInstalled">自动搜索</a-button>
        <a-button type="primary" @click="addEmulator">手动添加</a-button>
      </a-space>
    </header>

    <a-spin :spinning="loading">
      <div v-if="emulatorIndex.length === 0" class="empty-state">
        <a-empty description="暂无模拟器配置">
          <template #extra>
            <a-space>
              <a-button :loading="searching" @click="searchInstalled">自动搜索</a-button>
              <a-button type="primary" @click="addEmulator">手动添加</a-button>
            </a-space>
          </template>
        </a-empty>
      </div>

      <a-tabs
        v-else
        v-model:active-key="activeKey"
        type="card"
        class="emulator-tabs"
        @change="key => onTabChange(String(key))"
      >
        <a-tab-pane v-for="item in emulatorIndex" :key="item.uid">
          <template #tab>
            {{ emulatorData[item.uid]?.Info?.Name || '未命名模拟器' }}
          </template>

          <div class="tab-content">
            <section class="config-section">
              <div class="section-header">
                <h2>模拟器配置</h2>
                <a-space>
                  <a-spin v-if="savingMap[item.uid]" size="small" />
                  <a-popconfirm
                    title="确定删除此模拟器配置吗？"
                    ok-text="删除"
                    cancel-text="取消"
                    @confirm="deleteEmulator(item.uid)"
                  >
                    <a-button danger>删除</a-button>
                  </a-popconfirm>
                </a-space>
              </div>

              <a-descriptions :column="2" bordered size="small">
                <a-descriptions-item label="名称">
                  <a-input
                    v-model:value="ensureEditData(item.uid).name"
                    :bordered="false"
                    @blur="saveChange(item.uid, 'name')"
                  />
                </a-descriptions-item>
                <a-descriptions-item label="类型">
                  <a-select
                    v-model:value="ensureEditData(item.uid).type"
                    :options="emulatorTypeOptions"
                    :bordered="false"
                    style="width: 100%"
                    @change="saveChange(item.uid, 'type')"
                  />
                </a-descriptions-item>
                <a-descriptions-item label="路径" :span="2">
                  <a-input
                    v-model:value="ensureEditData(item.uid).path"
                    :bordered="false"
                    readonly
                    placeholder="请选择模拟器可执行文件"
                  >
                    <template #suffix>
                      <a-button type="link" size="small" @click="selectEmulatorPath(item.uid)">选择</a-button>
                    </template>
                  </a-input>
                </a-descriptions-item>
                <a-descriptions-item label="最大等待时间">
                  <a-input-number
                    v-model:value="ensureEditData(item.uid).max_wait_time"
                    :min="10"
                    :max="9999"
                    :step="5"
                    :bordered="false"
                    style="width: 100%"
                    @blur="saveChange(item.uid, 'max_wait_time')"
                  />
                </a-descriptions-item>
                <a-descriptions-item label="老板键">
                  <a-input
                    v-if="ensureEditData(item.uid).type !== 'mumu'"
                    v-model:value="bossKeyInputMap[item.uid]"
                    :disabled="recordingBossKey === item.uid"
                    :bordered="false"
                    placeholder="例如 Ctrl+Q"
                    @input="updateBossKeyInput(item.uid)"
                    @blur="setBossKeyFromInput(item.uid)"
                    @press-enter="setBossKeyFromInput(item.uid)"
                  >
                    <template #suffix>
                      <a-button
                        v-if="recordingBossKey !== item.uid"
                        size="small"
                        @click="startRecordBossKey(item.uid)"
                      >
                        录制
                      </a-button>
                      <a-button v-else size="small" danger @click="stopRecordBossKey">取消</a-button>
                    </template>
                  </a-input>
                  <span v-else class="muted">MuMu 模拟器无需配置老板键</span>
                </a-descriptions-item>
              </a-descriptions>
            </section>

            <section class="devices-section">
              <div class="section-header">
                <h2>设备列表</h2>
                <a-button size="small" @click="loadDevices(item.uid)">刷新</a-button>
              </div>

              <a-spin :spinning="loadingDevices.has(item.uid)">
                <a-empty v-if="activeDevices.length === 0" description="暂无设备信息">
                  <template #extra>
                    <a-button type="primary" @click="operateEmulator(item.uid, '0', 'open')">
                      启动模拟器
                    </a-button>
                  </template>
                </a-empty>

                <a-table
                  v-else
                  :data-source="activeDevices"
                  :pagination="false"
                  size="small"
                  row-key="key"
                  :scroll="{ x: 720, y: 'calc(100vh - 560px)' }"
                >
                  <a-table-column title="设备" data-index="index" width="80">
                    <template #default="{ text }">#{{ text }}</template>
                  </a-table-column>
                  <a-table-column title="状态" data-index="status" width="90">
                    <template #default="{ text }">
                      <a-tag :color="deviceStatus(text).color">{{ deviceStatus(text).text }}</a-tag>
                    </template>
                  </a-table-column>
                  <a-table-column title="名称" data-index="title" ellipsis />
                  <a-table-column title="ADB 地址" data-index="adb_address" ellipsis />
                  <a-table-column title="操作" width="230">
                    <template #default="{ record }">
                      <a-space>
                        <a-button
                          :disabled="record.status !== 0"
                          :loading="operatingDevices.has(`show:${item.uid}:${record.index}`)"
                          @click="operateEmulator(item.uid, String(record.index), 'show')"
                        >
                          显示
                        </a-button>
                        <a-button
                          v-if="canStartDevice(record.status)"
                          type="primary"
                          :loading="operatingDevices.has(`open:${item.uid}:${record.index}`)"
                          @click="operateEmulator(item.uid, String(record.index), 'open')"
                        >
                          启动
                        </a-button>
                        <a-button
                          v-else-if="canStopDevice(record.status)"
                          danger
                          :loading="operatingDevices.has(`close:${item.uid}:${record.index}`)"
                          @click="operateEmulator(item.uid, String(record.index), 'close')"
                        >
                          关闭
                        </a-button>
                      </a-space>
                    </template>
                  </a-table-column>
                </a-table>
              </a-spin>
            </section>
          </div>
        </a-tab-pane>
      </a-tabs>
    </a-spin>

    <a-modal v-model:open="showSearchModal" title="搜索到的模拟器" width="680px" :footer="null">
      <a-spin :spinning="searching">
        <a-empty v-if="searchResults.length === 0" description="未找到模拟器" />
        <a-list v-else item-layout="horizontal" :data-source="searchResults">
          <template #renderItem="{ item }">
            <a-list-item>
              <template #actions>
                <a-button type="primary" size="small" @click="importSearchResult(item)">导入</a-button>
              </template>
              <a-list-item-meta :title="item.name" :description="`${item.type} - ${item.path}`" />
            </a-list-item>
          </template>
        </a-list>
      </a-spin>
    </a-modal>
    </section>
  </a-config-provider>
</template>

<style scoped>
.emulator-page {
  height: 100%;
  min-height: calc(100vh - 96px);
  display: flex;
  flex-direction: column;
  gap: 16px;
  overflow: hidden;
}

.page-header,
.section-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
}

.page-header h1 {
  margin: 0;
  font-size: 28px;
  font-weight: 700;
  color: var(--ant-color-text);
}

.section-header h2 {
  margin: 0;
  font-size: 16px;
  font-weight: 600;
  color: var(--ant-color-text);
}

.empty-state {
  min-height: 420px;
  display: flex;
  align-items: center;
  justify-content: center;
}

.emulator-tabs {
  flex: 1;
  min-height: 0;
  padding: 16px;
  border: 1px solid var(--ant-color-border-secondary);
  border-radius: 8px;
  background: var(--app-background-card-bg, var(--ant-color-bg-container));
}

.tab-content {
  height: calc(100vh - 246px);
  min-height: 460px;
  display: flex;
  flex-direction: column;
  gap: 16px;
  overflow: hidden;
}

.config-section,
.devices-section {
  border: 1px solid var(--ant-color-border-secondary);
  border-radius: 8px;
  background: var(--app-background-card-bg, var(--ant-color-bg-container));
  padding: 16px;
}

.devices-section {
  flex: 1;
  min-height: 0;
  overflow: hidden;
}

.muted {
  color: var(--ant-color-text-tertiary);
}

@media (max-width: 768px) {
  .page-header,
  .section-header {
    align-items: flex-start;
    flex-direction: column;
  }

  .emulator-tabs {
    padding: 12px;
  }

  .tab-content {
    height: auto;
    min-height: 0;
    overflow: visible;
  }
}
</style>
