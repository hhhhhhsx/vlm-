/**
 * VLM 评测系统主应用逻辑
 */
class VLMApp {
    constructor() {
        this.currentTab = 'config';
        this.currentTaskId = null;
        this.pollTimer = null;
        this.connectionTimer = null;
        this.tasks = [];
        this.prompts = [];
        this.allBags = [];        // 远端可选 bag 列表
        this.selectedBags = [];   // 手动模式下选中的 bag 名称
        this.datasetMode = 'memory'; // memory | manual
        this.treeData = null;      // 存储原始树数据 (供搜索过滤)
        this.searchKeywords = [];  // 当前搜索关键词列表 (支持多个)
        this.isSearching = false;  // 是否处于搜索状态
        this.progressTaskId = null;  // 当前查看进度的任务 ID
        this.progressTimer = null;   // 进度自动刷新定时器
        this.selectedPromptKey = null; // 当前选中的预设 prompt key
        this.editingPromptKey = null;
        this.confirmResolver = null;
        this.taskSearchKeyword = '';
        this.taskStatusFilter = 'all';
        this.taskAutoRefresh = true;
        this.groupTasksByStatus = true;
        this.collapsedTaskStatus = this.loadCollapsedTaskStatus();
        this.forceHiddenTaskIds = ['sample_fp8_xl_20260305_160729'];
        this.hiddenTaskIds = this.loadHiddenTaskIds();
        this.lastTaskRefreshAt = null;
        // Bag 提取相关
        this.extractTaskId = null;   // 当前提取任务 ID
        this.extractTimer = null;    // 提取进度轮询定时器
        this.extractTreeData = null; // 提取页面的目录树数据
    }

    async init() {
        this.bindEvents();
        this.restoreLastTab();
        this.updateLayoutForTab();
        this.renderTaskMeta();
        this.updateTaskGroupToggleButton();
        this.restoreMemoryDataset();
        await this.loadConfigOptions();
        await this.refreshTaskList();
        await this.updateConnectionStatus();
        this.startPolling();
        this.startConnectionPolling();
        console.log('VLM 评测系统已初始化');
    }

    bindEvents() {
        // Tab 切换
        document.querySelectorAll('.nav-tab').forEach(tab => {
            tab.addEventListener('click', (e) => this.switchTab(e.target.dataset.tab));
        });

        // 创建 / 重置 / 刷新 / 返回
        document.getElementById('create-task-btn')?.addEventListener('click', () => this.createTask());
        document.getElementById('reset-form-btn')?.addEventListener('click', () => this.resetForm());
        document.getElementById('refresh-list-btn')?.addEventListener('click', () => this.refreshTaskList());
        document.getElementById('task-search-input')?.addEventListener('input', (e) => this.onTaskFilterChange(e.target.value, null));
        document.getElementById('task-status-filter')?.addEventListener('change', (e) => this.onTaskFilterChange(null, e.target.value));
        document.getElementById('task-auto-refresh')?.addEventListener('change', (e) => {
            this.taskAutoRefresh = !!e.target.checked;
            this.renderTaskMeta();
        });
        document.getElementById('task-group-toggle-btn')?.addEventListener('click', () => this.toggleTaskGroupMode());
        document.getElementById('batch-process-btn')?.addEventListener('click', () => this.batchProcessTasks());
        document.getElementById('batch-stop-btn')?.addEventListener('click', () => this.batchStopTasks());
        document.getElementById('back-to-list-btn')?.addEventListener('click', () => {
            document.getElementById('task-detail').style.display = 'none';
            document.getElementById('task-list-container').style.display = 'block';
        });

        // 图表 Tab 切换
        document.querySelectorAll('.chart-tab').forEach(tab => {
            tab.addEventListener('click', (e) => this.switchChartTab(e.target.dataset.chart));
        });

        // 提示词
        document.getElementById('prompt-select')?.addEventListener('change', (e) => {
            this.onPromptSelect(e.target.value);
        });
        document.querySelectorAll('input[name="prompt-type"]').forEach(radio => {
            radio.addEventListener('change', () => this.updatePromptVersions(radio.value));
        });

        // ===== 数据集模式切换 =====
        document.querySelectorAll('input[name="dataset-mode"]').forEach(radio => {
            radio.addEventListener('change', () => this.switchDatasetMode(radio.value));
        });

        // Bag 全选 / 取消全选
        document.getElementById('select-all-bags-btn')?.addEventListener('click', () => this.toggleAllBags(true));
        document.getElementById('deselect-all-bags-btn')?.addEventListener('click', () => this.toggleAllBags(false));
        document.getElementById('manual-select-all-bags-btn')?.addEventListener('click', () => this.toggleAllBags(true));
        document.getElementById('manual-deselect-all-bags-btn')?.addEventListener('click', () => this.toggleAllBags(false));

        // Bag 搜索
        document.getElementById('bag-search-input')?.addEventListener('input', (e) => {
            this.onSearchInput(e.target.value);
        });
        document.getElementById('select-search-results-btn')?.addEventListener('click', () => {
            this.selectAllSearchResults();
        });
        document.getElementById('manual-bag-search-input')?.addEventListener('input', (e) => {
            this.onSearchInput(e.target.value);
        });
        document.getElementById('manual-select-search-results-btn')?.addEventListener('click', () => {
            this.selectAllSearchResults();
        });

        // ===== Bag 提取相关 =====
        document.getElementById('start-extract-btn')?.addEventListener('click', () => this.startExtract());
        document.getElementById('stop-extract-btn')?.addEventListener('click', () => this.stopExtract());
        document.getElementById('refresh-extract-tree-btn')?.addEventListener('click', () => this.loadExtractTree());
        document.getElementById('extract-search-input')?.addEventListener('input', (e) => {
            this.onExtractSearchInput(e.target.value);
        });

        document.getElementById('prompt-refresh-btn')?.addEventListener('click', () => this.refreshPromptManager());
        document.getElementById('prompt-create-btn')?.addEventListener('click', () => this.showAddPromptModal());
        document.getElementById('prompt-mgr-search')?.addEventListener('input', () => this.renderPromptManagerList());
        document.querySelectorAll('input[name="prompt-mgr-type"]').forEach(radio => {
            radio.addEventListener('change', () => this.renderPromptManagerList());
        });
        document.getElementById('close-edit-prompt-btn')?.addEventListener('click', () => this.closeEditPromptModal());
        document.getElementById('cancel-edit-prompt-btn')?.addEventListener('click', () => this.closeEditPromptModal());
        document.getElementById('save-edit-prompt-btn')?.addEventListener('click', () => this.savePromptEdit());

        document.getElementById('confirm-modal-close')?.addEventListener('click', () => this.resolveConfirm(false));
        document.getElementById('confirm-modal-cancel')?.addEventListener('click', () => this.resolveConfirm(false));
        document.getElementById('confirm-modal-ok')?.addEventListener('click', () => this.resolveConfirm(true));
        document.getElementById('confirm-modal')?.addEventListener('click', (e) => {
            if (e.target.id === 'confirm-modal') this.resolveConfirm(false);
        });
        document.addEventListener('keydown', (e) => {
            if (e.key === 'Escape' && document.getElementById('confirm-modal')?.style.display === 'flex') {
                this.resolveConfirm(false);
            }
            if (e.key === '/' && !e.ctrlKey && !e.metaKey && !e.altKey) {
                const tagName = (e.target?.tagName || '').toLowerCase();
                if (tagName !== 'input' && tagName !== 'textarea' && tagName !== 'select') {
                    e.preventDefault();
                    this.focusTaskSearch();
                }
            }
        });
    }

    restoreLastTab() {
        const savedTab = localStorage.getItem('vlm_last_tab');
        if (savedTab && document.getElementById(`${savedTab}-tab`)) {
            this.switchTab(savedTab);
        }
    }

    loadCollapsedTaskStatus() {
        const raw = localStorage.getItem('vlm_collapsed_task_status');
        if (!raw) return {};
        try {
            return JSON.parse(raw) || {};
        } catch {
            return {};
        }
    }

    saveCollapsedTaskStatus() {
        localStorage.setItem('vlm_collapsed_task_status', JSON.stringify(this.collapsedTaskStatus));
    }

    loadHiddenTaskIds() {
        const raw = localStorage.getItem('vlm_hidden_tasks');
        const force = this.forceHiddenTaskIds || [];
        if (!raw) return force;
        try {
            const arr = JSON.parse(raw);
            if (!Array.isArray(arr)) return force;
            return Array.from(new Set([...force, ...arr]));
        } catch {
            return force;
        }
    }

    saveHiddenTaskIds() {
        localStorage.setItem('vlm_hidden_tasks', JSON.stringify(this.hiddenTaskIds));
    }

    getBagDomTargets() {
        const useInline = !!document.getElementById('manual-scene-list');
        const sceneListId = useInline ? 'manual-scene-list' : 'scene-list';
        return {
            sceneListId,
            sceneListSelector: `#${sceneListId}`,
            sceneListEl: document.getElementById(sceneListId),
            countLabelEl: document.getElementById(useInline ? 'manual-bag-count-label' : 'bag-count-label'),
            searchInputEl: document.getElementById(useInline ? 'manual-bag-search-input' : 'bag-search-input'),
            statusEl: document.getElementById(useInline ? 'manual-bag-search-status' : 'bag-search-status'),
            selectSearchBtnEl: document.getElementById(useInline ? 'manual-select-search-results-btn' : 'select-search-results-btn')
        };
    }

    // ==================== 数据集模式 ====================

    switchDatasetMode(mode) {
        this.datasetMode = mode;
        document.getElementById('memory-dataset-panel').style.display = mode === 'memory' ? 'block' : 'none';
        document.getElementById('manual-dataset-panel').style.display = mode === 'manual' ? 'block' : 'none';
        document.getElementById('bag-browser-card').style.display = 'none';

        if (mode === 'manual' && this.allBags.length === 0) {
            this.loadBagList();
        }
    }

    /** 恢复 localStorage 中记忆的上次数据集 */
    restoreMemoryDataset() {
        const saved = localStorage.getItem('vlm_last_dataset');
        const label = document.getElementById('memory-dataset-label');
        if (saved) {
            try {
                const info = JSON.parse(saved);
                label.textContent = `上次选择: ${info.bags.length} 个 Bag`;
                label.title = info.bags.join('\n');
            } catch {
                label.textContent = '暂无历史记录，请先使用手动模式选择';
            }
        }
    }

    /** 保存当前选中 bag 到 localStorage */
    saveMemoryDataset(bags) {
        localStorage.setItem('vlm_last_dataset', JSON.stringify({
            bags: bags,
            timestamp: new Date().toISOString()
        }));
    }

    /** 从 API 加载远端目录树 */
    async loadBagList() {
        const targets = this.getBagDomTargets();
        const listEl = targets.sceneListEl;
        const countLabel = targets.countLabelEl;
        if (!listEl) return;
        listEl.innerHTML = '<div class="empty-message">加载中...</div>';

        try {
            const data = await api.getLocalBags();
            const tree = data.tree || [];
            // 保存原始树数据 (供搜索过滤使用)
            this.treeData = tree;
            // 统计总 bag 数
            const totalBags = this._countBagsInTree(tree);
            if (countLabel) countLabel.textContent = `共 ${totalBags} 个 Bag`;

            if (tree.length === 0) {
                listEl.innerHTML = '<div class="empty-message">未找到可用目录</div>';
                return;
            }
            // 清空搜索状态
            this.searchKeywords = [];
            this.isSearching = false;
            const searchInput = targets.searchInputEl;
            if (searchInput) searchInput.value = '';
            // 渲染
            this.renderBagTree();
        } catch (error) {
            listEl.innerHTML = '<div class="empty-message">加载失败: ' + error.message + '</div>';
        }
    }

    /** 统计树中 bag 总数 */
    _countBagsInTree(nodes) {
        return nodes.reduce((sum, n) =>
            sum + (n.is_bag ? 1 : this._countBagsInTree(n.children || [])), 0);
    }

    // ==================== Bag 搜索 ====================

    /** 搜索输入变化处理 */
    onSearchInput(keyword) {
        // 支持空格、逗号、分号分隔多个关键词
        const rawKeywords = keyword.trim().toLowerCase();
        this.searchKeywords = rawKeywords
            .split(/[\s,;，；]+/)
            .filter(k => k.length > 0);
        this.isSearching = this.searchKeywords.length > 0;

        const targets = this.getBagDomTargets();
        const statusEl = targets.statusEl;
        const selectBtn = targets.selectSearchBtnEl;

        if (this.isSearching) {
            const matchedCount = this._countMatchedBags(this.treeData, this.searchKeywords);
            const keywordDisplay = this.searchKeywords.length > 1
                ? `（${this.searchKeywords.length} 个关键词）`
                : '';
            if (statusEl) statusEl.textContent = `找到 ${matchedCount} 个匹配的 Bag${keywordDisplay}`;
            if (selectBtn) selectBtn.style.display = matchedCount > 0 ? 'inline-block' : 'none';
        } else {
            if (statusEl) statusEl.textContent = '';
            if (selectBtn) selectBtn.style.display = 'none';
        }
        this.renderBagTree();
    }

    /** 递归统计匹配 bag 数量 (支持多关键词 OR) */
    _countMatchedBags(nodes, keywords) {
        if (!nodes || !keywords || keywords.length === 0) return 0;
        return nodes.reduce((count, node) => {
            if (node.is_bag) {
                const name = node.name.toLowerCase();
                const matched = keywords.some(kw => name.includes(kw));
                return count + (matched ? 1 : 0);
            }
            return count + this._countMatchedBags(node.children || [], keywords);
        }, 0);
    }

    /** 递归过滤树: 仅保留匹配 bag 及其祖先目录 (支持多关键词 OR) */
    _filterTree(nodes, keywords) {
        if (!keywords || keywords.length === 0) return nodes;
        return nodes.map(node => {
            if (node.is_bag) {
                const name = node.name.toLowerCase();
                const matched = keywords.some(kw => name.includes(kw));
                return matched ? { ...node, _matched: true } : null;
            }
            // 目录节点: 递归过滤子节点
            const filteredChildren = this._filterTree(node.children || [], keywords)
                .filter(c => c !== null);
            if (filteredChildren.length > 0) {
                return {
                    ...node,
                    children: filteredChildren,
                    bag_count: this._countBagsInTree(filteredChildren),
                    _autoExpand: true,
                };
            }
            return null;
        }).filter(n => n !== null);
    }

    /** 统一渲染入口: 处理搜索和普通模式 */
    renderBagTree() {
        if (!this.treeData) return;
        const targets = this.getBagDomTargets();
        const listEl = targets.sceneListEl;
        if (!listEl) return;

        // 保存当前选中状态
        const selectedPaths = this.selectedBags.slice();

        // 根据搜索状态决定渲染的树
        const treeToRender = this.isSearching
            ? this._filterTree(this.treeData, this.searchKeywords)
            : this.treeData;

        if (treeToRender.length === 0) {
            listEl.innerHTML = '<div class="empty-message">无匹配结果</div>';
            return;
        }

        this._nodeId = 0;
        listEl.innerHTML = this.renderTree(treeToRender, 0);

        // 恢复选中状态
        this._restoreCheckboxStates(selectedPaths, targets.sceneListSelector);
    }

    /** 恢复之前的 checkbox 选中状态 */
    _restoreCheckboxStates(selectedPaths, sceneListSelector = '#scene-list') {
        const pathSet = new Set(selectedPaths);
        document.querySelectorAll(`${sceneListSelector} input[type="checkbox"]`).forEach(cb => {
            if (pathSet.has(cb.value)) {
                cb.checked = true;
                const item = cb.closest('.bag-item');
                if (item) item.classList.add('selected');
            }
        });
        // 保持 selectedBags 包含所有之前选中的 (包括当前不可见的)
        this.selectedBags = selectedPaths;
        this.updateSelectionSummary();
    }

    /** 选中所有搜索匹配的 Bag */
    selectAllSearchResults() {
        if (!this.isSearching) return;
        const targets = this.getBagDomTargets();
        document.querySelectorAll(`${targets.sceneListSelector} .bag-item.search-match input[type="checkbox"]`).forEach(cb => {
            cb.checked = true;
        });
        this.onBagCheckChange();
    }

    /** 展开所有树节点 */
    expandAllNodes() {
        document.querySelectorAll('.tree-children').forEach(el => el.classList.add('expanded'));
        document.querySelectorAll('.scene-toggle').forEach(el => el.classList.add('expanded'));
    }

    /** 更新选中数量显示 */
    updateSelectionSummary() {
        document.getElementById('selected-bags-summary').textContent =
            `已选择 ${this.selectedBags.length} 个 Bag`;
    }

    /** 递归渲染目录树 */
    renderTree(nodes, depth) {
        return nodes.map(node => {
            const id = this._nodeId++;
            if (node.is_bag) {
                // 叶子节点 (bag) - 带 checkbox
                const matchClass = node._matched ? ' search-match' : '';
                return `<label class="bag-item${matchClass}" style="padding-left:${16 + depth * 20}px" data-path="${node.path}">
                    <input type="checkbox" value="${node.path}" onchange="app.onBagCheckChange()">
                    <span class="bag-item-name" title="${node.name}">${node.name}</span>
                    <span class="bag-item-count">${node.image_count} 张</span>
                </label>`;
            }
            // 中间节点 (目录) - 可折叠
            const childrenHtml = this.renderTree(node.children || [], depth + 1);
            const expandedClass = node._autoExpand ? ' expanded' : '';
            return `<div class="tree-group">
                <div class="tree-header" style="padding-left:${10 + depth * 20}px" onclick="app.toggleTreeNode(${id})">
                    <span class="scene-toggle${expandedClass}" id="tree-toggle-${id}">&#9654;</span>
                    <span class="scene-name">${node.name}</span>
                    <span class="scene-badge">${node.bag_count || 0} Bag</span>
                </div>
                <div class="tree-children${expandedClass}" id="tree-children-${id}">${childrenHtml}</div>
            </div>`;
        }).join('');
    }

    /** 展开/折叠树节点 */
    toggleTreeNode(id) {
        const childrenEl = document.getElementById(`tree-children-${id}`);
        const toggleEl = document.getElementById(`tree-toggle-${id}`);
        const expanded = childrenEl.classList.toggle('expanded');
        toggleEl.classList.toggle('expanded', expanded);
    }

    /** checkbox 变化回调 */
    onBagCheckChange() {
        const targets = this.getBagDomTargets();
        const checkboxes = document.querySelectorAll(`${targets.sceneListSelector} input[type="checkbox"]`);
        this.selectedBags = [];
        checkboxes.forEach(cb => {
            const item = cb.closest('.bag-item');
            if (item) item.classList.toggle('selected', cb.checked);
            if (cb.checked) this.selectedBags.push(cb.value);
        });
        this.updateSelectionSummary();
    }

    /** 全选 / 取消全选 */
    toggleAllBags(selectAll) {
        const targets = this.getBagDomTargets();
        document.querySelectorAll(`${targets.sceneListSelector} input[type="checkbox"]`).forEach(cb => {
            cb.checked = selectAll;
        });
        if (selectAll) {
            this.expandAllNodes();
        }
        this.onBagCheckChange();
    }

    /** 获取当前数据集选择结果 (返回 bag 名称数组) */
    getSelectedDataset() {
        if (this.datasetMode === 'manual') {
            return this.selectedBags;
        }
        // 记忆模式: 读 localStorage
        const saved = localStorage.getItem('vlm_last_dataset');
        if (saved) {
            try { return JSON.parse(saved).bags || []; }
            catch { return []; }
        }
        return [];
    }

    // ==================== Tab 切换 ====================

    switchTab(tabName) {
        this.currentTab = tabName;
        localStorage.setItem('vlm_last_tab', tabName);
        document.querySelectorAll('.nav-tab').forEach(tab => {
            tab.classList.toggle('active', tab.dataset.tab === tabName);
        });
        document.querySelectorAll('.tab-content').forEach(content => {
            content.classList.toggle('active', content.id === `${tabName}-tab`);
        });
        
        // 切换到 Bag提取器 Tab 时自动加载目录树
        if (tabName === 'extract' && !this.extractTreeData) {
            this.loadExtractTree();
        }
        
        // 切换到批量调度 Tab 时初始化
        if (tabName === 'batch' && typeof batchScheduler !== 'undefined') {
            if (!batchScheduler.initialized) {
                batchScheduler.init();
            } else {
                // 刷新队列列表
                batchScheduler.refreshBatchList();
            }
        }
        if (tabName === 'storage' && typeof batchScheduler !== 'undefined') {
            if (!batchScheduler.initialized) {
                batchScheduler.init().then(() => {
                    batchScheduler.refreshStorageSpaceOnly();
                    batchScheduler.refreshStorageBags();
                });
            } else {
                batchScheduler.refreshStorageSpaceOnly();
                batchScheduler.refreshStorageBags();
            }
        }
        if (tabName === 'prompt') {
            this.refreshPromptManager();
        }
        this.updateLayoutForTab();
    }

    focusTaskSearch() {
        if (this.currentTab !== 'tasks') {
            this.switchTab('tasks');
        }
        const searchInput = document.getElementById('task-search-input');
        if (searchInput) {
            searchInput.focus();
            searchInput.select();
        }
    }

    updateLayoutForTab() {
        const container = document.querySelector('.main-container');
        if (!container) return;
        const isConfig = this.currentTab === 'config';
        container.classList.toggle('config-wide', isConfig);
        container.classList.toggle('no-config-sidebar', !isConfig);
    }

    switchChartTab(chartType) {
        document.querySelectorAll('.chart-tab').forEach(tab => {
            tab.classList.toggle('active', tab.dataset.chart === chartType);
        });
        document.querySelectorAll('.chart-panel').forEach(panel => {
            panel.classList.toggle('active', panel.id === `${chartType}-chart-panel`);
        });
    }

    // ==================== 加载配置 ====================

    async loadConfigOptions() {
        try {
            // LLM / VIT
            const modulesData = await api.getModules();
            const llmSelect = document.getElementById('llm-select');
            llmSelect.innerHTML = '<option value="">请选择 LLM 引擎...</option>';
            (modulesData.llm || []).forEach(m => {
                const opt = document.createElement('option');
                opt.value = m.name; opt.textContent = m.label;
                llmSelect.appendChild(opt);
            });
            const vitSelect = document.getElementById('vit-select');
            vitSelect.innerHTML = '<option value="">请选择 VIT 引擎...</option>';
            (modulesData.vit || []).forEach(m => {
                const opt = document.createElement('option');
                opt.value = m.name; opt.textContent = m.label;
                vitSelect.appendChild(opt);
            });

            // 提示词
            await this.loadPrompts();
            const defaultType = document.querySelector('input[name="prompt-type"]:checked')?.value || 'xl';
            this.updatePromptVersions(defaultType);
        } catch (error) {
            this.showMessage('加载配置失败: ' + error.message, 'error');
        }
    }

    // ==================== 提示词 ====================

    async loadPrompts() {
        const promptsData = await api.getPrompts();
        this.prompts = promptsData.prompts || [];
    }

    updatePromptVersions(type) {
        const promptSelect = document.getElementById('prompt-select');
        const preview = document.getElementById('prompt-preview');
        const filtered = this.prompts.filter(p => p.type === type);
        promptSelect.innerHTML = '';
        if (filtered.length === 0) {
            promptSelect.innerHTML = '<option value="">暂无该类型的提示词版本</option>';
            preview.style.display = 'none';
            return;
        }
        filtered.forEach((p, i) => {
            const opt = document.createElement('option');
            opt.value = p.key; opt.textContent = p.key;
            promptSelect.appendChild(opt);
            if (i === 0) this.onPromptSelect(p.key);
        });
    }

    onPromptSelect(key) {
        const preview = document.getElementById('prompt-preview');
        const customPrompt = document.getElementById('custom-prompt');
        this.selectedPromptKey = key;  // 保存选中的 prompt key
        console.log('[DEBUG] onPromptSelect:', key);
        if (!key) { preview.style.display = 'none'; return; }
        const prompt = this.prompts.find(p => p.key === key);
        if (prompt) {
            // 将 \n 字面量转换为实际换行符
            const displayText = prompt.text.replace(/\\n/g, '\n');
            preview.style.display = 'block';
            preview.textContent = displayText;
            if (customPrompt) customPrompt.value = displayText;
        }
    }

    async refreshPromptManager() {
        try {
            await this.loadPrompts();
            this.renderPromptManagerList();
        } catch (error) {
            this.showMessage('加载提示词失败: ' + error.message, 'error');
        }
    }

    renderPromptManagerList() {
        const tbody = document.getElementById('prompt-manager-tbody');
        if (!tbody) return;
        const keyword = (document.getElementById('prompt-mgr-search')?.value || '').trim().toLowerCase();
        const typeFilter = document.querySelector('input[name="prompt-mgr-type"]:checked')?.value || 'all';
        let list = this.prompts.slice();
        if (typeFilter !== 'all') {
            list = list.filter(p => p.type === typeFilter);
        }
        if (keyword) {
            list = list.filter(p =>
                (p.key || '').toLowerCase().includes(keyword) ||
                (p.name || '').toLowerCase().includes(keyword)
            );
        }
        const countEl = document.getElementById('prompt-manager-count');
        if (countEl) {
            countEl.textContent = `共 ${list.length} 条`;
        }
        if (list.length === 0) {
            tbody.innerHTML = '<tr><td colspan="5" class="prompt-empty-cell">暂无匹配结果</td></tr>';
            return;
        }
        tbody.innerHTML = list.map(prompt => {
            const preview = (prompt.text || '').replace(/\\n/g, '\n').replace(/\n+/g, ' ').slice(0, 140);
            const typeLabel = prompt.type === 'xl' ? '关键词' : prompt.type === 'lrb' ? '字典' : prompt.type;
            return `<tr>
                <td><div class="prompt-manager-key">${this.escapeHtml(prompt.key || '')}</div></td>
                <td>${this.escapeHtml(prompt.name || '')}</td>
                <td><span class="prompt-manager-type">${this.escapeHtml(typeLabel)}</span></td>
                <td><div class="prompt-manager-preview">${this.escapeHtml(preview || '-')}</div></td>
                <td>
                    <div class="prompt-manager-actions">
                        <button class="btn btn-secondary btn-sm" onclick="app.showEditPromptModal('${this.escapeAttr(prompt.key || '')}')">编辑</button>
                        <button class="btn btn-danger btn-sm" onclick="app.deletePrompt('${this.escapeAttr(prompt.key || '')}')">删除</button>
                    </div>
                </td>
            </tr>`;
        }).join('');
    }

    showEditPromptModal(key) {
        const prompt = this.prompts.find(p => p.key === key);
        if (!prompt) {
            this.showMessage('未找到对应提示词', 'error');
            return;
        }
        this.editingPromptKey = key;
        document.getElementById('edit-prompt-key').value = prompt.key || '';
        document.getElementById('edit-prompt-name').value = prompt.name || '';
        document.getElementById('edit-prompt-text').value = (prompt.text || '').replace(/\\n/g, '\n');
        document.querySelector(`input[name="edit-prompt-type"][value="${prompt.type || 'xl'}"]`).checked = true;
        document.getElementById('edit-prompt-modal').style.display = 'flex';
    }

    closeEditPromptModal() {
        this.editingPromptKey = null;
        document.getElementById('edit-prompt-modal').style.display = 'none';
    }

    async savePromptEdit() {
        if (!this.editingPromptKey) return;
        const newKey = document.getElementById('edit-prompt-key').value.trim();
        const name = document.getElementById('edit-prompt-name').value.trim();
        const type = document.querySelector('input[name="edit-prompt-type"]:checked')?.value || 'xl';
        const text = document.getElementById('edit-prompt-text').value.trim();
        if (!newKey) {
            this.showMessage('请输入提示词 Key', 'error');
            return;
        }
        if (!text) {
            this.showMessage('请输入提示词内容', 'error');
            return;
        }
        try {
            await api.updatePrompt(this.editingPromptKey, { new_key: newKey, name, type, text });
            this.showMessage(`提示词 "${newKey}" 已更新`, 'success');
            this.closeEditPromptModal();
            await this.loadPrompts();
            this.updatePromptVersions(document.querySelector('input[name="prompt-type"]:checked')?.value || 'xl');
            this.renderPromptManagerList();
        } catch (e) {
            this.showMessage(`更新失败: ${e.message}`, 'error');
        }
    }

    async deletePrompt(key) {
        const ok = await this.showConfirmDialog(`确认删除提示词 "${key}" 吗？`, { title: '删除提示词' });
        if (!ok) return;
        try {
            await api.deletePrompt(key);
            this.showMessage(`提示词 "${key}" 已删除`, 'success');
            await this.loadPrompts();
            this.updatePromptVersions(document.querySelector('input[name="prompt-type"]:checked')?.value || 'xl');
            this.renderPromptManagerList();
        } catch (e) {
            this.showMessage(`删除失败: ${e.message}`, 'error');
        }
    }

    escapeHtml(text) {
        return String(text)
            .replace(/&/g, '&amp;')
            .replace(/</g, '&lt;')
            .replace(/>/g, '&gt;')
            .replace(/"/g, '&quot;')
            .replace(/'/g, '&#39;');
    }

    escapeAttr(text) {
        return this.escapeHtml(text).replace(/`/g, '&#96;');
    }

    // ==================== 任务创建 ====================

    async createTask() {
        const config = this.collectFormData();

        if (!config.llm_engine) { this.showMessage('请选择 LLM 引擎', 'error'); return; }
        if (!config.vit_engine) { this.showMessage('请选择 VIT 引擎', 'error'); return; }
        if (!config.data_paths || config.data_paths.length === 0) {
            this.showMessage('请选择测试数据集', 'error'); return;
        }

        const btn = document.getElementById('create-task-btn');
        const progressContainer = document.getElementById('task-progress-container');
        const progressBar = document.getElementById('task-progress-bar');
        const progressPercent = document.getElementById('task-progress-percent');
        const progressMessage = document.getElementById('task-progress-message');
        const progressTitle = document.getElementById('task-progress-title');

        try {
            btn.disabled = true;
            btn.textContent = '创建中...';
            
            // 显示进度条
            progressContainer.style.display = 'block';
            progressContainer.className = 'task-progress-container';
            progressTitle.textContent = '正在创建任务...';
            progressBar.style.width = '0%';
            progressPercent.textContent = '0%';
            progressMessage.textContent = '准备中...';

            let finalResult = null;

            // 使用流式 API
            finalResult = await api.createTaskStream(config, (progress) => {
                // 更新进度条
                const pct = Math.round((progress.progress || 0) * 100);
                progressBar.style.width = pct + '%';
                progressPercent.textContent = pct + '%';
                progressMessage.textContent = progress.message || '';

                // 错误状态
                if (progress.status === 'error') {
                    progressContainer.className = 'task-progress-container error';
                    progressTitle.textContent = '任务创建失败';
                }
            });

            if (!finalResult || finalResult.error) {
                progressContainer.className = 'task-progress-container error';
                progressTitle.textContent = '任务创建失败';
                progressMessage.textContent = finalResult?.error || '未知错误';
                this.showMessage('任务创建失败: ' + (finalResult?.error || '未知错误'), 'error');
                return;
            }

            // 成功
            progressContainer.className = 'task-progress-container success';
            progressTitle.textContent = '任务创建完成';
            progressBar.style.width = '100%';
            progressPercent.textContent = '100%';

            // 保存到记忆
            this.saveMemoryDataset(config.data_paths);
            this.restoreMemoryDataset();

            // 构建部署摘要
            let summary = `任务 ${finalResult.task_id} 创建成功`;
            const deploy = finalResult.deploy || {};
            if (deploy.engines) {
                const llmStatus = deploy.engines.llm?.uploaded ? '已上传' : '已存在';
                const vitStatus = deploy.engines.vit?.uploaded ? '已上传' : '已存在';
                summary += ` | LLM:${llmStatus}, VIT:${vitStatus}`;
            }
            if (deploy.bags) {
                summary += ` | Bag: ${deploy.bags.existing}已存在, ${deploy.bags.uploaded}已上传`;
            }
            if (finalResult.triggered) {
                summary += ' | 已触发推理';
            }

            progressMessage.textContent = summary;
            this.showMessage(summary, 'success');

            // 3秒后隐藏进度条并跳转
            setTimeout(() => {
                progressContainer.style.display = 'none';
                this.switchTab('tasks');
                this.refreshTaskList();
            }, 3000);

        } catch (error) {
            progressContainer.className = 'task-progress-container error';
            progressTitle.textContent = '任务创建失败';
            progressMessage.textContent = error.message;
            this.showMessage('创建任务失败: ' + error.message, 'error');
        } finally {
            btn.disabled = false;
            btn.textContent = '创建任务';
        }
    }

    collectFormData() {
        const formData = {
            llm_engine: document.getElementById('llm-select').value,
            vit_engine: document.getElementById('vit-select').value,
            data_paths: this.getSelectedDataset(),
            prompt_type: document.querySelector('input[name="prompt-type"]:checked')?.value || 'xl',
            prompt_text: document.getElementById('custom-prompt')?.value || null,
            prompt_key: this.selectedPromptKey || null,
            bag_level: true,
            sample_interval: parseFloat(document.getElementById('sample-interval')?.value) || 1.0,
            sample_mode: document.getElementById('sample-mode')?.value || 'time',
            max_tokens: parseInt(document.getElementById('max-tokens')?.value) || 128,
            img_input: document.getElementById('img-input')?.value || 'stitching',
            timed_inference: true,
            send_to_host: true,
            trigger_task: true
        };
        console.log('[DEBUG] collectFormData:', formData.prompt_key, formData.prompt_text?.substring(0, 50));
        return formData;
    }

    resetForm() {
        document.getElementById('llm-select').value = '';
        document.getElementById('vit-select').value = '';
        document.querySelector('input[name="dataset-mode"][value="memory"]').checked = true;
        this.switchDatasetMode('memory');
        this.selectedBags = [];
        document.getElementById('prompt-select').value = '';
        document.getElementById('prompt-preview').style.display = 'none';
        document.querySelector('input[name="prompt-type"][value="xl"]').checked = true;
        document.getElementById('sample-interval').value = '1.0';
        document.getElementById('sample-mode').value = 'time';
        document.getElementById('max-tokens').value = '128';
        document.getElementById('img-input').value = 'stitching';
        document.getElementById('custom-prompt').value = '';
        this.selectedPromptKey = null;
    }

    // ==================== 任务列表 ====================

    async refreshTaskList() {
        try {
            const data = await api.getTaskList();
            this.tasks = data.tasks || [];
            // 按时间降序排列（最新的在前）
            this.tasks.sort((a, b) => {
                // 优先使用 created_at，否则从 task_id 提取时间戳
                const getTime = (task) => {
                    if (task.created_at) {
                        // 格式: YYYYMMDD_HHMMSS 或 YYYY-MM-DD HH:MM:SS
                        const ts = task.created_at.replace(/[-:\s]/g, '');
                        return ts;
                    }
                    // 从 task_id 提取: YYYYMMDD_HHMMSS_...
                    const parts = task.task_id.split('_');
                    return parts.slice(0, 2).join('');
                };
                return getTime(b).localeCompare(getTime(a));
            });
            this.lastTaskRefreshAt = new Date();
            this.renderTaskList();
            this.renderTaskMeta();
        } catch (error) {
            this.showMessage('获取任务列表失败: ' + error.message, 'error');
            this.renderTaskMeta();
        }
    }

    renderTaskList() {
        const container = document.getElementById('task-cards-container');
        if (!container) return;
        const filteredTasks = this.getFilteredTasks();
        if (this.tasks.length === 0) {
            container.innerHTML = '<div class="empty-message">暂无任务，先去配置面板创建一个任务吧。</div>';
            return;
        }
        if (filteredTasks.length === 0) {
            container.innerHTML = '<div class="empty-message">当前筛选条件下没有任务，试试清空筛选条件。</div>';
            return;
        }
        if (!this.groupTasksByStatus) {
            container.innerHTML = filteredTasks.map(task => this.renderTaskCard(task)).join('');
            return;
        }

        const statusOrder = ['inferencing', 'running', 'processing', 'created', 'completed', 'failed', 'stopped', 'not_found'];
        const statusMap = {};
        filteredTasks.forEach(task => {
            const key = task.status || 'not_found';
            if (!statusMap[key]) statusMap[key] = [];
            statusMap[key].push(task);
        });
        const sortedStatus = Object.keys(statusMap).sort((a, b) => {
            const ia = statusOrder.indexOf(a);
            const ib = statusOrder.indexOf(b);
            const va = ia === -1 ? 999 : ia;
            const vb = ib === -1 ? 999 : ib;
            return va - vb;
        });
        container.innerHTML = sortedStatus.map(status => {
            const sc = CONFIG.STATUS[status] || CONFIG.STATUS.not_found;
            const list = statusMap[status];
            const collapsed = !!this.collapsedTaskStatus[status];
            return `<div class="task-status-section">
                <div class="task-status-section-header" onclick="app.toggleStatusGroup('${status}')">
                    <span class="task-status-section-title">${sc.icon} ${sc.label}</span>
                    <div style="display:flex; align-items:center; gap:8px;">
                        <span class="task-status-toggle">${collapsed ? '展开' : '收起'}</span>
                        <span class="status-badge" style="background-color:${sc.color}15;color:${sc.color};border:1px solid ${sc.color}30">${list.length} 条</span>
                    </div>
                </div>
                <div class="task-cards" style="display:${collapsed ? 'none' : 'flex'};">${list.map(task => this.renderTaskCard(task)).join('')}</div>
            </div>`;
        }).join('');
    }

    renderTaskCard(task) {
        const sc = CONFIG.STATUS[task.status] || CONFIG.STATUS.not_found;
        const parts = task.task_id.split('_');
        const llmEngine = task.llm_engine || '-';
        const vitEngine = task.vit_engine || '-';
        const bagCount = task.bag_count || '-';
        const formatEngine = (name) => {
            if (!name || name === '-') return '-';
            return name.replace(/^(llm_|vit_)/, '').replace(/_engine$/, '').toUpperCase();
        };
        const canProcess = ['created', 'inferencing'].includes(task.status);
        const canStop = ['inferencing', 'running'].includes(task.status);
        const createdTime = task.created_at ? this.formatStateTimestamp(task.created_at) : this.formatTimestamp(parts.slice(0, 2).join('_'));
        return `<div class="task-card">
            <div class="task-card-header">
                <span class="task-card-id" title="${task.task_id}">${task.task_id}</span>
                <span class="status-badge" style="background-color:${sc.color}15;color:${sc.color};border:1px solid ${sc.color}30">${sc.icon} ${sc.label}</span>
            </div>
            <div class="task-card-body">
                <div class="task-card-info">
                    <div class="task-info-item">
                        <span class="task-info-label">LLM</span>
                        <span class="task-info-value">${formatEngine(llmEngine)}</span>
                    </div>
                    <div class="task-info-item">
                        <span class="task-info-label">VIT</span>
                        <span class="task-info-value">${formatEngine(vitEngine)}</span>
                    </div>
                    <div class="task-info-item">
                        <span class="task-info-label">Bag数</span>
                        <span class="task-info-value">${bagCount}</span>
                    </div>
                    <div class="task-info-item">
                        <span class="task-info-label">提示词版本</span>
                        <span class="task-info-value" title="${task.prompt_key || '-'}">${task.prompt_key || '-'}</span>
                    </div>
                    <div class="task-info-item">
                        <span class="task-info-label">创建时间</span>
                        <span class="task-info-value">${createdTime}</span>
                    </div>
                </div>
            </div>
            <div class="task-card-actions">
                ${canProcess ? `<button class="btn btn-sm btn-secondary" onclick="app.showProgress('${task.task_id}')">进度</button>` : ''}
                ${canStop ? `<button class="btn btn-sm btn-danger" onclick="app.stopTask('${task.task_id}')">停止</button>` : ''}
                ${canProcess ? `<button class="btn btn-sm btn-primary" onclick="app.processTask('${task.task_id}')">处理</button>` : ''}
                ${task.status === 'completed' ? `<button class="btn btn-sm btn-outline-secondary" onclick="app.processTask('${task.task_id}')">重新处理</button>` : ''}
                <button class="btn btn-sm btn-primary" onclick="app.viewTask('${task.task_id}')" ${task.status !== 'completed' ? 'disabled' : ''}>查看</button>
                <button class="btn btn-sm btn-secondary" onclick="app.downloadTask('${task.task_id}')" ${task.status !== 'completed' ? 'disabled' : ''}>下载</button>
                <button class="btn btn-sm btn-danger" onclick="app.deleteTask('${task.task_id}')">删除</button>
            </div>
        </div>`;
    }

    getFilteredTasks() {
        const kw = this.taskSearchKeyword.trim().toLowerCase();
        return this.tasks.filter(task => {
            if (this.hiddenTaskIds.includes(task.task_id)) return false;
            const statusMatched = this.taskStatusFilter === 'all' || task.status === this.taskStatusFilter;
            if (!statusMatched) return false;
            if (!kw) return true;
            const haystack = [
                task.task_id,
                task.llm_engine,
                task.vit_engine,
                task.prompt_key,
                task.prompt_type,
                task.created_at
            ].filter(Boolean).join(' ').toLowerCase();
            return haystack.includes(kw);
        });
    }

    onTaskFilterChange(keyword, status) {
        if (keyword !== null) this.taskSearchKeyword = keyword;
        if (status !== null) this.taskStatusFilter = status;
        this.renderTaskList();
        this.renderTaskMeta();
    }

    toggleTaskGroupMode() {
        this.groupTasksByStatus = !this.groupTasksByStatus;
        this.updateTaskGroupToggleButton();
        this.renderTaskList();
    }

    updateTaskGroupToggleButton() {
        const btn = document.getElementById('task-group-toggle-btn');
        if (btn) btn.textContent = this.groupTasksByStatus ? '平铺显示' : '按状态分组';
    }

    toggleStatusGroup(status) {
        this.collapsedTaskStatus[status] = !this.collapsedTaskStatus[status];
        this.saveCollapsedTaskStatus();
        this.renderTaskList();
    }

    showBatchProgress(title, done, total, message) {
        const panel = document.getElementById('task-batch-progress');
        const titleEl = document.getElementById('task-batch-progress-title');
        const countEl = document.getElementById('task-batch-progress-count');
        const fillEl = document.getElementById('task-batch-progress-fill');
        const logEl = document.getElementById('task-batch-progress-log');
        if (!panel || !titleEl || !countEl || !fillEl || !logEl) return;
        panel.style.display = 'block';
        titleEl.textContent = title;
        countEl.textContent = `${done} / ${total}`;
        fillEl.style.width = `${total > 0 ? (done / total) * 100 : 0}%`;
        logEl.textContent = message;
    }

    hideBatchProgress() {
        const panel = document.getElementById('task-batch-progress');
        if (panel) panel.style.display = 'none';
    }

    async batchProcessTasks() {
        const candidates = this.getFilteredTasks().filter(task => ['created', 'inferencing'].includes(task.status));
        if (candidates.length === 0) {
            this.showMessage('当前没有可批量后处理的任务', 'info');
            return;
        }
        const ok = await this.showConfirmDialog(`将对 ${candidates.length} 个任务执行后处理（不含 Bag 全图统计），是否继续？`, { title: '批量后处理' });
        if (!ok) return;
        let success = 0;
        for (let i = 0; i < candidates.length; i++) {
            const task = candidates[i];
            this.showBatchProgress('批量后处理进度', i, candidates.length, `正在处理：${task.task_id}`);
            try {
                await api.processTask(task.task_id, false);
                success += 1;
            } catch {}
            this.showBatchProgress('批量后处理进度', i + 1, candidates.length, `已完成：${task.task_id}`);
        }
        this.showMessage(`批量后处理完成：成功 ${success} / ${candidates.length}`, success === candidates.length ? 'success' : 'info');
        setTimeout(() => this.hideBatchProgress(), 2500);
        this.refreshTaskList();
    }

    async batchStopTasks() {
        const candidates = this.getFilteredTasks().filter(task => ['inferencing', 'running'].includes(task.status));
        if (candidates.length === 0) {
            this.showMessage('当前没有可批量停止的任务', 'info');
            return;
        }
        const ok = await this.showConfirmDialog(`将停止 ${candidates.length} 个运行中任务，是否继续？`, { title: '批量停止任务' });
        if (!ok) return;
        let success = 0;
        for (let i = 0; i < candidates.length; i++) {
            const task = candidates[i];
            this.showBatchProgress('批量停止进度', i, candidates.length, `正在停止：${task.task_id}`);
            try {
                const res = await api.stopTask(task.task_id);
                if (res?.success) success += 1;
            } catch {}
            this.showBatchProgress('批量停止进度', i + 1, candidates.length, `已处理：${task.task_id}`);
        }
        this.showMessage(`批量停止完成：成功 ${success} / ${candidates.length}`, success === candidates.length ? 'success' : 'info');
        setTimeout(() => this.hideBatchProgress(), 2500);
        this.refreshTaskList();
    }

    renderTaskMeta() {
        const summaryEl = document.getElementById('task-list-summary');
        const refreshEl = document.getElementById('task-last-refresh');
        if (summaryEl) {
            const shown = this.getFilteredTasks().length;
            summaryEl.textContent = `显示 ${shown} / 总计 ${this.tasks.length} 条任务`;
        }
        if (refreshEl) {
            if (!this.lastTaskRefreshAt) {
                refreshEl.textContent = '最近更新: -';
            } else {
                const timeText = this.lastTaskRefreshAt.toLocaleTimeString('zh-CN', { hour12: false });
                refreshEl.textContent = `最近更新: ${timeText}${this.taskAutoRefresh ? '（自动）' : '（手动）'}`;
            }
        }
    }

    /** 格式化 state.json 中的时间戳 (YYYYMMDD_HHMMSS 或 YYYY-MM-DD HH:MM:SS) */
    formatStateTimestamp(timestamp) {
        if (!timestamp) return '-';
        // 如果已经是格式化的时间
        if (timestamp.includes('-') && timestamp.includes(':')) {
            return timestamp;
        }
        // 否则按 task_id 格式解析
        return this.formatTimestamp(timestamp);
    }

    async viewTask(taskId) {
        this.currentTaskId = taskId;
        try {
            const data = await api.getTaskMetrics(taskId);
            const metrics = data.metrics || {};
            document.getElementById('detail-task-id').textContent = taskId;
            const parts = taskId.split('_');
            document.getElementById('detail-model').textContent = parts[2] || '-';
            document.getElementById('detail-prompt-type').textContent = (parts[3] || 'xl').toUpperCase();
            document.getElementById('detail-timestamp').textContent = this.formatTimestamp(parts.slice(0, 2).join('_'));
            const statusData = await api.getTaskStatus(taskId);
            const sc = CONFIG.STATUS[statusData.status] || CONFIG.STATUS.not_found;
            document.getElementById('detail-status').innerHTML =
                `<span class="status-badge" style="background-color:${sc.color}20;color:${sc.color}">${sc.icon} ${sc.label}</span>`;
            this.updateMetricCards(metrics);
            chartRenderer.renderMetricsBar('metrics-bar-chart', metrics);
            chartRenderer.renderConfusionPie('confusion-pie-chart', metrics);
            document.getElementById('task-list-container').style.display = 'none';
            document.getElementById('task-detail').style.display = 'block';
        } catch (error) {
            this.showMessage('获取任务详情失败: ' + error.message, 'error');
        }
    }

    updateMetricCards(metrics) {
        // 检测嵌套 vs 扁平格式
        if (metrics.frame_level) {
            this._fillMetricGroup('frame', metrics.frame_level);
            this._fillMetricGroup('bag', metrics.bag_level || {});
        } else {
            // 兼容旧格式 (扁平结构)
            this._fillMetricGroup('frame', metrics);
        }
    }

    _fillMetricGroup(prefix, data) {
        const gv = (keys) => {
            for (const k of keys) {
                if (data[k] !== undefined)
                    return typeof data[k] === 'number' ? data[k].toFixed(2) : data[k];
            }
            return '-';
        };
        const el = (id) => document.getElementById(`${prefix}-${id}`);
        if (el('accuracy')) el('accuracy').textContent = gv(['准确率(Accuracy)', '准确率']) + '%';
        if (el('precision')) el('precision').textContent = gv(['精确率(Precision)', '精确率']) + '%';
        if (el('recall')) el('recall').textContent = gv(['召回率(Recall)', '召回率']) + '%';
        if (el('fpr')) el('fpr').textContent = gv(['误检率(FPR/误报率)', '误检率']) + '%';
        if (el('fnr')) el('fnr').textContent = gv(['漏检率(FNR/漏报率)', '漏检率']) + '%';
        if (el('tp')) el('tp').textContent = gv(['tp', 'TP']);
        if (el('fp')) el('fp').textContent = gv(['fp', 'FP']);
        if (el('tn')) el('tn').textContent = gv(['tn', 'TN']);
        if (el('fn')) el('fn').textContent = gv(['fn', 'FN']);
        if (el('skip')) el('skip').textContent = gv(['skip', 'Skip']);
    }

    downloadTask(taskId) { api.downloadPackage(taskId); }

    async processTask(taskId) {
        // 询问是否运行 Bag True/False 统计
        const runBagStats = await this.showConfirmDialog('是否同时运行 Bag 全图 True/False 统计？\n\n点击"确定"：统计所有图片的 True/False 比例\n点击"取消"：仅计算评测指标', { title: '后处理选项' });

        // 显示进度弹窗
        const modal = document.getElementById('progress-modal');
        document.getElementById('progress-modal-title').textContent = '后处理进度';
        const logEl = document.getElementById('progress-log-content');
        const statusBadge = document.getElementById('progress-status-badge');
        const progressInfo = document.getElementById('progress-info');
        
        logEl.textContent = `任务: ${taskId}\n准备中...\n`;
        statusBadge.textContent = '处理中';
        statusBadge.className = 'status-badge status-badge-lg running';
        progressInfo.textContent = '0%';
        modal.style.display = 'flex';

        try {
            const finalResult = await api.processTaskStream(taskId, runBagStats, (data) => {
                const pct = Math.round((data.progress || 0) * 100);
                progressInfo.textContent = `${pct}%`;
                
                // 格式化日志行
                const timestamp = new Date().toLocaleTimeString('zh-CN', { hour12: false });
                const message = data.message || '';
                const statusMark = data.status === 'done' ? '[OK]' : data.status === 'error' ? '[ERR]' : '[..]';
                
                logEl.textContent += `[${timestamp}] ${statusMark} ${pct}% ${message}\n`;
                
                // 自动滚动到底部
                const container = document.getElementById('progress-log-container');
                container.scrollTop = container.scrollHeight;
            });

            if (finalResult && finalResult.success) {
                statusBadge.textContent = '完成';
                statusBadge.className = 'status-badge status-badge-lg completed';
                progressInfo.textContent = '100%';
                logEl.textContent += '\n-------- 后处理完成 --------\n';
                this.showMessage(finalResult.message || '后处理完成', 'success');
            } else {
                statusBadge.textContent = '失败';
                statusBadge.className = 'status-badge status-badge-lg failed';
                logEl.textContent += `\n-------- 失败: ${finalResult?.message || '未知错误'} --------\n`;
                this.showMessage(finalResult?.message || '处理失败', 'error');
            }
            this.refreshTaskList();
        } catch (error) {
            statusBadge.textContent = '错误';
            statusBadge.className = 'status-badge status-badge-lg failed';
            logEl.textContent += `\n-------- 错误: ${error.message} --------\n`;
            this.showMessage('处理失败: ' + error.message, 'error');
        }
    }

    async stopTask(taskId) {
        const ok = await this.showConfirmDialog(`确定要停止任务 ${taskId} 吗？\n\n停止后无法恢复，需要重新创建任务。`, { title: '停止任务' });
        if (!ok) {
            return;
        }
        
        this.showMessage(`正在停止任务 ${taskId}...`, 'info');
        try {
            const result = await api.stopTask(taskId);
            if (result.success) {
                this.showMessage(result.message, 'success');
            } else {
                this.showMessage(result.message || '停止失败', 'error');
            }
            this.refreshTaskList();
        } catch (error) {
            const msg = String(error?.message || '');
            if (msg.includes('未找到任务') || msg.includes('未找到')) {
                this.showMessage(`任务 ${taskId} 未检测到运行进程，按已停止处理`, 'info');
                this.refreshTaskList();
                return;
            }
            this.showMessage('停止任务失败: ' + error.message, 'error');
        }
    }

    async deleteTask(taskId) {
        const ok = await this.showConfirmDialog(`确定删除任务 ${taskId} 吗？\n\n会删除本地结果目录，若任务仍在运行会先尝试停止。`, { title: '删除任务' });
        if (!ok) return;
        this.showMessage(`正在删除任务 ${taskId}...`, 'info');
        try {
            const result = await api.deleteTask(taskId, true);
            if (result.success) {
                this.showMessage(result.message || '删除成功', 'success');
            } else {
                this.hiddenTaskIds.push(taskId);
                this.hiddenTaskIds = Array.from(new Set(this.hiddenTaskIds));
                this.saveHiddenTaskIds();
                this.showMessage((result.message || '后端删除失败') + '，已从当前列表隐藏', 'info');
            }
            this.refreshTaskList();
        } catch (error) {
            this.hiddenTaskIds.push(taskId);
            this.hiddenTaskIds = Array.from(new Set(this.hiddenTaskIds));
            this.saveHiddenTaskIds();
            this.showMessage('后端未提供删除能力，已从当前列表隐藏该任务', 'info');
            this.refreshTaskList();
        }
    }

    startPolling() {
        this.pollTimer = setInterval(() => {
            if (this.currentTab === 'tasks' && this.taskAutoRefresh) this.refreshTaskList();
        }, CONFIG.POLL_INTERVAL);
    }

    stopPolling() {
        if (this.pollTimer) { clearInterval(this.pollTimer); this.pollTimer = null; }
    }

    async updateConnectionStatus() {
        const hostDot = document.getElementById('host-connection-dot');
        const hostText = document.getElementById('host-connection-text');
        const ipdDot = document.getElementById('ipd-connection-dot');
        const ipdText = document.getElementById('ipd-connection-text');
        if (!hostDot || !hostText || !ipdDot || !ipdText) return;
        try {
            const [ipdOk, hostOk] = await Promise.all([api.checkHealth(), api.checkPromptHealth()]);
            hostDot.classList.remove('connected', 'disconnected');
            ipdDot.classList.remove('connected', 'disconnected');
            hostDot.classList.add(hostOk ? 'connected' : 'disconnected');
            ipdDot.classList.add(ipdOk ? 'connected' : 'disconnected');
            hostText.textContent = hostOk ? '已连接（上位机）' : '上位机异常';
            ipdText.textContent = ipdOk ? '已连接（IPD域控）' : 'IPD域控异常';
        } catch {
            hostDot.classList.remove('connected');
            ipdDot.classList.remove('connected');
            hostDot.classList.add('disconnected');
            ipdDot.classList.add('disconnected');
            hostText.textContent = '上位机异常';
            ipdText.textContent = 'IPD域控异常';
        }
    }

    startConnectionPolling() {
        this.connectionTimer = setInterval(() => this.updateConnectionStatus(), 15000);
    }

    showMessage(message, type = 'info') {
        const toast = document.getElementById('toast');
        toast.textContent = message;
        toast.className = `toast ${type} show`;
        const duration = type === 'success' ? 5000 : 3000;
        setTimeout(() => toast.classList.remove('show'), duration);
    }

    showConfirmDialog(message, options = {}) {
        const modal = document.getElementById('confirm-modal');
        const titleEl = document.getElementById('confirm-modal-title');
        const messageEl = document.getElementById('confirm-modal-message');
        if (!modal || !titleEl || !messageEl) {
            return Promise.resolve(false);
        }
        titleEl.textContent = options.title || '请确认操作';
        messageEl.textContent = message || '';
        modal.style.display = 'flex';
        return new Promise(resolve => {
            this.confirmResolver = resolve;
        });
    }

    resolveConfirm(result) {
        const modal = document.getElementById('confirm-modal');
        if (modal) modal.style.display = 'none';
        if (this.confirmResolver) {
            this.confirmResolver(!!result);
            this.confirmResolver = null;
        }
    }

    // 配置分组折叠切换
    toggleSection(sectionId) {
        const section = document.getElementById(sectionId);
        if (section) {
            section.classList.toggle('collapsed');
        }
    }

    formatTimestamp(timestamp) {
        if (!timestamp) return '-';
        const m = timestamp.match(/(\d{4})(\d{2})(\d{2})_(\d{2})(\d{2})(\d{2})/);
        return m ? `${m[1]}-${m[2]}-${m[3]} ${m[4]}:${m[5]}:${m[6]}` : timestamp;
    }

    // ==================== 推理进度查看 ====================

    async showProgress(taskId) {
        this.progressTaskId = taskId;
        const modal = document.getElementById('progress-modal');
        document.getElementById('progress-modal-title').textContent = '推理进度';
        document.getElementById('progress-log-content').textContent = `任务: ${taskId}\n正在连接域控制器...\n`;
        
        const badge = document.getElementById('progress-status-badge');
        badge.textContent = '检测中';
        badge.className = 'status-badge status-badge-lg created';
        
        document.getElementById('progress-info').textContent = '';
        modal.style.display = 'flex';

        await this.refreshProgress();
        this._startProgressAutoRefresh();
    }

    closeProgressModal() {
        document.getElementById('progress-modal').style.display = 'none';
        this._stopProgressAutoRefresh();
        this.progressTaskId = null;
    }

    async refreshProgress() {
        if (!this.progressTaskId) return;
        const badge = document.getElementById('progress-status-badge');
        const info = document.getElementById('progress-info');
        const logPre = document.getElementById('progress-log-content');
        const logContainer = document.getElementById('progress-log-container');

        try {
            const data = await api.getInferenceProgress(this.progressTaskId);

            // 更新状态徽章
            if (data.result_exists) {
                badge.textContent = '推理完成';
                badge.className = 'status-badge status-badge-lg completed';
                info.textContent = '结果文件已生成，可点击"处理"进行后处理';
                this._stopProgressAutoRefresh();
            } else if (data.running) {
                badge.textContent = '推理中';
                badge.className = 'status-badge status-badge-lg running';
                info.textContent = data.progress ? `进度: ${data.progress}` : '正在处理...';
            } else {
                badge.textContent = '未检测到进程';
                badge.className = 'status-badge status-badge-lg paused';
                info.textContent = data.error ? `错误: ${data.error}` : '进程可能已结束或尚未启动';
            }

            // 更新日志
            if (data.log_tail) {
                logPre.textContent = data.log_tail;
            } else {
                logPre.textContent = '[等待日志输出...]\n';
            }
            // 自动滚动到底部
            logContainer.scrollTop = logContainer.scrollHeight;
        } catch (e) {
            badge.textContent = '连接失败';
            badge.className = 'status-badge status-badge-lg failed';
            logPre.textContent = `获取进度失败: ${e.message}`;
        }
    }

    _startProgressAutoRefresh() {
        this._stopProgressAutoRefresh();
        this.progressTimer = setInterval(() => {
            const autoRefresh = document.getElementById('progress-auto-refresh');
            if (autoRefresh && autoRefresh.checked) {
                this.refreshProgress();
            }
        }, 5000);
    }

    _stopProgressAutoRefresh() {
        if (this.progressTimer) {
            clearInterval(this.progressTimer);
            this.progressTimer = null;
        }
    }

    // ==================== 提示词管理 ====================

    showAddPromptModal() {
        document.getElementById('add-prompt-modal').style.display = 'flex';
        document.getElementById('new-prompt-key').value = '';
        document.getElementById('new-prompt-name').value = '';
        document.getElementById('new-prompt-text').value = '';
        document.querySelector('input[name="new-prompt-type"][value="xl"]').checked = true;
    }

    closeAddPromptModal() {
        document.getElementById('add-prompt-modal').style.display = 'none';
    }

    async saveNewPrompt() {
        const key = document.getElementById('new-prompt-key').value.trim();
        const name = document.getElementById('new-prompt-name').value.trim();
        const type = document.querySelector('input[name="new-prompt-type"]:checked').value;
        const text = document.getElementById('new-prompt-text').value.trim();

        if (!key) {
            this.showMessage('请输入提示词 Key', 'error');
            return;
        }
        if (!text) {
            this.showMessage('请输入提示词内容', 'error');
            return;
        }

        try {
            const result = await api.addPrompt({ key, name, type, text });
            if (result.error) {
                this.showMessage(result.error, 'error');
                return;
            }
            this.showMessage(`提示词 "${key}" 已保存`, 'success');
            this.closeAddPromptModal();
            // 刷新提示词列表
            await this.loadPrompts();
            // 自动选中新添加的提示词
            const currentType = document.querySelector('input[name="prompt-type"]:checked').value;
            if (type === currentType) {
                this.updatePromptVersions(type);
                document.getElementById('prompt-select').value = key;
                this.onPromptSelect(key);
            }
            this.renderPromptManagerList();
        } catch (e) {
            this.showMessage(`保存失败: ${e.message}`, 'error');
        }
    }

    // ==================== 指标计算器 ====================

    calcMetrics() {
        const tp = parseInt(document.getElementById('calc-tp').value) || 0;
        const fp = parseInt(document.getElementById('calc-fp').value) || 0;
        const tn = parseInt(document.getElementById('calc-tn').value) || 0;
        const fn = parseInt(document.getElementById('calc-fn').value) || 0;
        const total = tp + fp + tn + fn;

        if (total === 0) {
            this.showMessage('请至少输入一个大于 0 的值', 'error');
            return;
        }

        const acc = (tp + tn) / total;
        const prec = (tp + fp) > 0 ? tp / (tp + fp) : 0;
        const rec = (tp + fn) > 0 ? tp / (tp + fn) : 0;
        const f1 = (prec + rec) > 0 ? 2 * prec * rec / (prec + rec) : 0;
        const fpr = (fp + tn) > 0 ? fp / (fp + tn) : 0;
        const fnr = (tp + fn) > 0 ? fn / (tp + fn) : 0;

        const fmt = (v) => (v * 100).toFixed(2) + '%';
        document.getElementById('calc-accuracy').textContent = fmt(acc);
        document.getElementById('calc-precision').textContent = fmt(prec);
        document.getElementById('calc-recall').textContent = fmt(rec);
        document.getElementById('calc-f1').textContent = fmt(f1);
        document.getElementById('calc-fpr').textContent = fmt(fpr);
        document.getElementById('calc-fnr').textContent = fmt(fnr);
        document.getElementById('calc-results').style.display = 'block';
        const emptyEl = document.getElementById('calc-empty');
        if (emptyEl) emptyEl.style.display = 'none';
    }

    resetCalc() {
        ['calc-tp', 'calc-fp', 'calc-tn', 'calc-fn'].forEach(id => {
            document.getElementById(id).value = '0';
        });
        document.getElementById('calc-results').style.display = 'none';
        const emptyEl = document.getElementById('calc-empty');
        if (emptyEl) emptyEl.style.display = 'block';
    }

    // ==================== Bag 提取功能 ====================

    /** 加载提取页面的目录树 */
    async loadExtractTree() {
        const container = document.getElementById('extract-tree-container');
        if (!container) return;
        container.innerHTML = '<div class="loading-hint">加载中...</div>';
        try {
            const data = await api.getLocalBags();
            this.extractTreeData = data.tree || [];
            // 统计总 bag 数
            const totalBags = this._countBags(this.extractTreeData);
            document.getElementById('extract-bag-count').textContent = `共 ${totalBags} 个 Bag`;
            this._extractNodeId = 10000; // 重置节点ID计数器
            this.renderExtractTree(this.extractTreeData, container);
        } catch (error) {
            container.innerHTML = `<div class="error-hint">加载失败: ${error.message}</div>`;
        }
    }

    /** 统计树中的 bag 总数 */
    _countBags(nodes) {
        let count = 0;
        for (const node of nodes) {
            if (node.is_bag) {
                count++;
            } else if (node.children) {
                count += this._countBags(node.children);
            }
        }
        return count;
    }

    /** 渲染提取目录树 */
    renderExtractTree(nodes, container) {
        if (!nodes || nodes.length === 0) {
            container.innerHTML = '<div class="empty-hint">暂无数据</div>';
            return;
        }
        container.innerHTML = this._renderExtractTreeNodes(nodes, 0);
    }

    _renderExtractTreeNodes(nodes, depth) {
        return nodes.map(node => {
            const id = this._extractNodeId++;
            if (node.is_bag) {
                // Bag 叶子节点 - 可点击选择
                return `<div class="bag-item" style="padding-left:${16 + depth * 20}px" 
                            onclick="app.selectExtractPath('${node.path}')" data-path="${node.path}">
                    <span class="bag-item-name" title="${node.name}">${node.name}</span>
                    <span class="bag-item-count">${node.image_count || 0} 张</span>
                </div>`;
            }
            // 目录节点 - 可折叠
            const childrenHtml = this._renderExtractTreeNodes(node.children || [], depth + 1);
            return `<div class="tree-group">
                <div class="tree-header" style="padding-left:${10 + depth * 20}px">
                    <span class="scene-toggle" id="extract-toggle-${id}" onclick="app.toggleExtractNode(${id}); event.stopPropagation();">&#9654;</span>
                    <span class="scene-name" onclick="app.selectExtractPath('${node.path}')">${node.name}</span>
                    <span class="scene-badge">${node.bag_count || 0} Bag</span>
                </div>
                <div class="tree-children" id="extract-children-${id}">${childrenHtml}</div>
            </div>`;
        }).join('');
    }

    /** 展开/折叠提取树节点 */
    toggleExtractNode(id) {
        const childrenEl = document.getElementById(`extract-children-${id}`);
        const toggleEl = document.getElementById(`extract-toggle-${id}`);
        if (childrenEl && toggleEl) {
            const expanded = childrenEl.classList.toggle('expanded');
            toggleEl.classList.toggle('expanded', expanded);
        }
    }

    /** 提取器搜索过滤 */
    onExtractSearchInput(value) {
        const keywords = value.trim().toLowerCase().split(/[\s,;，；]+/).filter(k => k);
        if (keywords.length === 0) {
            // 清除搜索，显示原始树
            this.renderExtractTree(this.extractTreeData, document.getElementById('extract-tree-container'));
            return;
        }
        // 过滤树
        const filtered = this._filterExtractTree(this.extractTreeData, keywords);
        this.renderExtractTree(filtered, document.getElementById('extract-tree-container'));
        // 展开所有匹配的节点
        document.querySelectorAll('#extract-tree-container .scene-toggle').forEach(el => el.classList.add('expanded'));
        document.querySelectorAll('#extract-tree-container .tree-children').forEach(el => el.classList.add('expanded'));
    }

    _filterExtractTree(nodes, keywords) {
        const result = [];
        for (const node of nodes) {
            const nameMatch = keywords.some(kw => node.name.toLowerCase().includes(kw));
            if (node.is_bag) {
                if (nameMatch) result.push({ ...node });
            } else {
                const filteredChildren = this._filterExtractTree(node.children || [], keywords);
                if (nameMatch || filteredChildren.length > 0) {
                    result.push({
                        ...node,
                        children: filteredChildren,
                        bag_count: this._countBags(filteredChildren),
                    });
                }
            }
        }
        return result;
    }

    /** 选择提取路径 */
    selectExtractPath(path) {
        document.getElementById('extract-path').value = path;
        // 高亮选中的项
        document.querySelectorAll('#extract-tree-container .bag-item, #extract-tree-container .scene-name').forEach(el => {
            el.classList.remove('selected');
        });
        const selectedEl = document.querySelector(`#extract-tree-container [data-path="${path}"]`);
        if (selectedEl) selectedEl.classList.add('selected');
        this.showMessage(`已选择: ${path}`, 'info');
    }

    /** 启动提取任务 */
    async startExtract() {
        const mode = document.getElementById('extract-mode').value;
        const path = document.getElementById('extract-path').value.trim();

        if (!path) {
            this.showMessage('请输入或选择 Bag 路径', 'error');
            return;
        }

        // 确认对话框
        const modeText = mode === 'single' ? '单个 Bag' : '批量模式';
        const ok = await this.showConfirmDialog(`确定要开始提取吗？\n\n模式: ${modeText}\n路径: ${path}`, { title: '开始提取任务' });
        if (!ok) {
            return;
        }

        this.showMessage('正在创建提取任务...', 'info');
        document.getElementById('start-extract-btn').disabled = true;

        try {
            const result = await api.startRosbagExtract(mode, path);
            if (result.success) {
                this.extractTaskId = result.task_id;
                this.showMessage(`提取任务已启动: ${result.task_id}`, 'success');
                this.showExtractProgress(result.task_id);
                this.startExtractPolling();
            } else {
                this.showMessage(result.message || '创建任务失败', 'error');
            }
        } catch (error) {
            this.showMessage('创建任务失败: ' + error.message, 'error');
        } finally {
            document.getElementById('start-extract-btn').disabled = false;
        }
    }

    /** 显示提取进度面板 */
    showExtractProgress(taskId) {
        document.getElementById('extract-task-id').textContent = taskId;
        document.getElementById('extract-progress-info').style.display = 'block';
        document.getElementById('stop-extract-btn').style.display = 'inline-block';
        document.getElementById('extract-status-badge').textContent = '运行中';
        document.getElementById('extract-status-badge').style.cssText = 'background:#FF980020;color:#FF9800';
        document.getElementById('extract-log-output').textContent = '[任务启动中...]';
    }

    /** 刷新提取进度 */
    async refreshExtractProgress() {
        if (!this.extractTaskId) return;

        try {
            const data = await api.getExtractProgress(this.extractTaskId);
            const badge = document.getElementById('extract-status-badge');
            const logEl = document.getElementById('extract-log-output');
            const progressEl = document.getElementById('extract-progress-text');

            // 更新日志
            if (data.log_tail) {
                logEl.textContent = data.log_tail;
                logEl.scrollTop = logEl.scrollHeight;
            }

            // 更新进度
            progressEl.textContent = data.progress || '-';

            // 更新状态
            if (data.status === 'completed') {
                badge.textContent = '已完成';
                badge.style.cssText = 'background:#4CAF5020;color:#4CAF50';
                this.stopExtractPolling();
                this.showMessage('提取任务已完成', 'success');
            } else if (data.status === 'failed' || data.status === 'error') {
                badge.textContent = '失败';
                badge.style.cssText = 'background:#F4433620;color:#F44336';
                this.stopExtractPolling();
            } else if (data.running) {
                badge.textContent = '运行中';
                badge.style.cssText = 'background:#FF980020;color:#FF9800';
            } else {
                badge.textContent = '未知';
                badge.style.cssText = 'background:#9E9E9E20;color:#9E9E9E';
            }
        } catch (error) {
            console.error('获取提取进度失败:', error);
        }
    }

    /** 启动提取进度轮询 */
    startExtractPolling() {
        this.stopExtractPolling();
        this.refreshExtractProgress();
        this.extractTimer = setInterval(() => this.refreshExtractProgress(), 3000);
    }

    /** 停止提取进度轮询 */
    stopExtractPolling() {
        if (this.extractTimer) {
            clearInterval(this.extractTimer);
            this.extractTimer = null;
        }
    }

    /** 停止提取任务 */
    async stopExtract() {
        if (!this.extractTaskId) {
            this.showMessage('没有正在运行的提取任务', 'error');
            return;
        }

        const ok = await this.showConfirmDialog('确定要停止提取任务吗？', { title: '停止提取任务' });
        if (!ok) {
            return;
        }

        try {
            const result = await api.stopExtract(this.extractTaskId);
            if (result.success) {
                this.showMessage(result.message, 'success');
                this.stopExtractPolling();
                document.getElementById('extract-status-badge').textContent = '已停止';
                document.getElementById('extract-status-badge').style.cssText = 'background:#607D8B20;color:#607D8B';
                document.getElementById('stop-extract-btn').style.display = 'none';
            } else {
                this.showMessage(result.message || '停止失败', 'error');
            }
        } catch (error) {
            this.showMessage('停止任务失败: ' + error.message, 'error');
        }
    }
}

const app = new VLMApp();
window.appConfirm = (message, options = {}) => app.showConfirmDialog(message, options);
document.addEventListener('DOMContentLoaded', () => app.init());
