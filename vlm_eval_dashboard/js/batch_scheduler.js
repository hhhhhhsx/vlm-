/**
 * 批量任务调度器
 */
class BatchScheduler {
    constructor() {
        this.selectedBags = [];
        this.selectedPrompts = [];
        this.selectedLlmEngines = [];
        this.selectedVitEngines = [];
        this.llmModules = [];
        this.vitModules = [];
        this.treeData = null;
        this.promptsData = [];
        this.previewResult = null;
        this.initialized = false;
        this.expandedGroups = new Set();  // 追踪展开的文件夹
        this.searchKeywords = [];          // 当前搜索关键词
        this.isSearching = false;          // 是否处于搜索状态
    }

    /**
     * 初始化
     */
    async init() {
        if (this.initialized) return;
        // 绑定事件
        document.querySelectorAll('input[name="batch-strategy"]').forEach(radio => {
            radio.addEventListener('change', () => this.onStrategyChange());
        });
        
        document.getElementById('batch-bag-search')?.addEventListener('input', (e) => {
            this.onBagSearchInput(e.target.value);
        });
        document.getElementById('batch-enable-model-combo')?.addEventListener('change', (e) => {
            this.onModelComboToggle(e.target.checked);
        });
        
        // 加载数据
        await this.loadEngines();
        await this.loadPrompts();
        await this.loadBagTree();
        await this.refreshBatchList();
        
        this.initialized = true;
    }

    /**
     * 加载引擎列表
     */
    async loadEngines() {
        try {
            const data = await api.getModules();
            this.llmModules = data.llm || [];
            this.vitModules = data.vit || [];
            
            const llmSelect = document.getElementById('batch-llm-select');
            llmSelect.innerHTML = '<option value="">请选择 LLM 引擎...</option>';
            this.llmModules.forEach(m => {
                const opt = document.createElement('option');
                opt.value = m.name;
                opt.textContent = m.label;
                llmSelect.appendChild(opt);
            });
            
            const vitSelect = document.getElementById('batch-vit-select');
            vitSelect.innerHTML = '<option value="">请选择 VIT 引擎...</option>';
            this.vitModules.forEach(m => {
                const opt = document.createElement('option');
                opt.value = m.name;
                opt.textContent = m.label;
                vitSelect.appendChild(opt);
            });
            this.renderModelMultiLists();
        } catch (e) {
            console.error('加载引擎列表失败:', e);
        }
    }

    renderModelMultiLists() {
        const llmList = document.getElementById('batch-llm-multi-list');
        const vitList = document.getElementById('batch-vit-multi-list');
        if (llmList) {
            llmList.innerHTML = this.llmModules.map(m => `
                <label class="prompt-checkbox-item">
                    <input type="checkbox" value="${m.name}" onchange="batchScheduler.onModelCheckChange('llm', this)">
                    <div class="prompt-info">
                        <div class="prompt-key">${m.label}</div>
                        <div class="prompt-type">${m.name}</div>
                    </div>
                </label>
            `).join('') || '<div class="empty-hint">暂无 LLM 引擎</div>';
        }
        if (vitList) {
            vitList.innerHTML = this.vitModules.map(m => `
                <label class="prompt-checkbox-item">
                    <input type="checkbox" value="${m.name}" onchange="batchScheduler.onModelCheckChange('vit', this)">
                    <div class="prompt-info">
                        <div class="prompt-key">${m.label}</div>
                        <div class="prompt-type">${m.name}</div>
                    </div>
                </label>
            `).join('') || '<div class="empty-hint">暂无 VIT 引擎</div>';
        }
    }

    onModelComboToggle(enabled) {
        const panel = document.getElementById('batch-model-combo-panel');
        if (panel) panel.style.display = enabled ? 'block' : 'none';
    }

    onModelCheckChange(type, checkbox) {
        const list = type === 'llm' ? this.selectedLlmEngines : this.selectedVitEngines;
        const val = checkbox.value;
        if (checkbox.checked) {
            if (!list.includes(val)) list.push(val);
        } else {
            const idx = list.indexOf(val);
            if (idx >= 0) list.splice(idx, 1);
        }
    }

    getModelSelection() {
        const useCombo = !!document.getElementById('batch-enable-model-combo')?.checked;
        const llmEngine = document.getElementById('batch-llm-select')?.value;
        const vitEngine = document.getElementById('batch-vit-select')?.value;
        if (!useCombo) {
            return {
                useCombo,
                llmEngine,
                vitEngine,
                llmEngines: llmEngine ? [llmEngine] : [],
                vitEngines: vitEngine ? [vitEngine] : [],
                comboCount: llmEngine && vitEngine ? 1 : 0,
            };
        }
        const llmEngines = [...this.selectedLlmEngines];
        const vitEngines = [...this.selectedVitEngines];
        return {
            useCombo,
            llmEngine: llmEngines[0] || llmEngine,
            vitEngine: vitEngines[0] || vitEngine,
            llmEngines,
            vitEngines,
            comboCount: llmEngines.length * vitEngines.length,
        };
    }

    /**
     * 加载提示词列表（多选）
     */
    async loadPrompts() {
        try {
            const data = await api.getPrompts();
            this.promptsData = data.prompts || [];
            
            const container = document.getElementById('batch-prompts-list');
            if (!this.promptsData.length) {
                container.innerHTML = '<div class="empty-hint">暂无提示词模板</div>';
                return;
            }
            
            container.innerHTML = this.promptsData.map(p => `
                <label class="prompt-checkbox-item">
                    <input type="checkbox" value="${p.key}" onchange="batchScheduler.onPromptCheckChange(this)">
                    <div class="prompt-info">
                        <div class="prompt-key">${p.key}</div>
                        <div class="prompt-type">类型: ${p.type === 'xl' ? '关键词' : '字典'}</div>
                    </div>
                </label>
            `).join('');
        } catch (e) {
            console.error('加载提示词失败:', e);
        }
    }

    /**
     * 加载 Bag 目录树
     */
    async loadBagTree() {
        try {
            const data = await api.getLocalBags();
            this.treeData = data.tree || [];
            this.renderBagTree(this.treeData);
        } catch (e) {
            console.error('加载 Bag 目录失败:', e);
            document.getElementById('batch-bag-tree').innerHTML = 
                '<div class="error-hint">加载失败</div>';
        }
    }

    /**
     * 渲染 Bag 目录树
     */
    renderBagTree(nodes) {
        const container = document.getElementById('batch-bag-tree');
        if (!nodes || nodes.length === 0) {
            container.innerHTML = '<div class="empty-hint">暂无数据</div>';
            return;
        }
        container.innerHTML = this._renderTreeNodes(nodes);
    }

    _renderTreeNodes(nodes, depth = 0, parentPath = '') {
        return nodes.map(node => {
            const nodePath = parentPath ? `${parentPath}/${node.name}` : node.name;
            if (node.is_bag) {
                const isSelected = this.selectedBags.includes(node.path);
                return `
                    <div class="bag-item ${isSelected ? 'selected' : ''}" 
                         data-path="${node.path}" 
                         onclick="batchScheduler.toggleBagSelection('${node.path}')">
                        <input type="checkbox" ${isSelected ? 'checked' : ''} 
                               onclick="event.stopPropagation(); batchScheduler.toggleBagSelection('${node.path}')">
                        <span class="bag-item-name">${node.name}</span>
                        <span class="bag-item-count">${node.image_count || 0} 张</span>
                    </div>
                `;
            } else {
                const childrenHtml = this._renderTreeNodes(node.children || [], depth + 1, nodePath);
                const isExpanded = this.expandedGroups.has(nodePath);
                const allBagPaths = this._collectBagPaths(node.children || []);
                const selectedCount = allBagPaths.filter(p => this.selectedBags.includes(p)).length;
                const isAllSelected = allBagPaths.length > 0 && selectedCount === allBagPaths.length;
                const isPartial = selectedCount > 0 && selectedCount < allBagPaths.length;
                return `
                    <div class="tree-group" data-group="${nodePath}">
                        <div class="tree-header">
                            <span class="scene-toggle ${isExpanded ? 'expanded' : ''}" 
                                  onclick="batchScheduler.toggleTreeNode(this, '${nodePath}')">▶</span>
                            <input type="checkbox" ${isAllSelected ? 'checked' : ''} 
                                   ${isPartial ? 'class="partial"' : ''}
                                   onclick="event.stopPropagation(); batchScheduler.toggleFolderSelection('${nodePath}')"
                                   title="选择文件夹下所有 Bags">
                            <span class="scene-name" onclick="batchScheduler.toggleTreeNode(this.parentElement.querySelector('.scene-toggle'), '${nodePath}')">${node.name}</span>
                            <span class="scene-badge">${node.bag_count || 0} bags</span>
                        </div>
                        <div class="tree-children ${isExpanded ? 'expanded' : ''}">
                            ${childrenHtml}
                        </div>
                    </div>
                `;
            }
        }).join('');
    }

    /** 收集节点下所有 bag 路径 */
    _collectBagPaths(nodes) {
        const paths = [];
        for (const node of nodes) {
            if (node.is_bag) {
                paths.push(node.path);
            } else if (node.children) {
                paths.push(...this._collectBagPaths(node.children));
            }
        }
        return paths;
    }

    /** 根据路径找到节点 */
    _findNodeByPath(nodes, targetPath, currentPath = '') {
        for (const node of nodes) {
            const nodePath = currentPath ? `${currentPath}/${node.name}` : node.name;
            if (nodePath === targetPath) return node;
            if (!node.is_bag && node.children) {
                const found = this._findNodeByPath(node.children, targetPath, nodePath);
                if (found) return found;
            }
        }
        return null;
    }

    toggleTreeNode(toggleEl, groupPath) {
        const isExpanded = this.expandedGroups.has(groupPath);
        if (isExpanded) {
            this.expandedGroups.delete(groupPath);
        } else {
            this.expandedGroups.add(groupPath);
        }
        toggleEl.classList.toggle('expanded');
        const children = toggleEl.closest('.tree-header').nextElementSibling;
        children.classList.toggle('expanded');
    }

    /** 选择/取消文件夹下所有 Bags */
    toggleFolderSelection(groupPath) {
        const node = this._findNodeByPath(this.treeData, groupPath);
        if (!node) return;
        
        const allBagPaths = this._collectBagPaths(node.children || []);
        const selectedCount = allBagPaths.filter(p => this.selectedBags.includes(p)).length;
        const shouldSelect = selectedCount < allBagPaths.length;
        
        if (shouldSelect) {
            // 添加所有未选中的
            for (const path of allBagPaths) {
                if (!this.selectedBags.includes(path)) {
                    this.selectedBags.push(path);
                }
            }
        } else {
            // 移除所有
            this.selectedBags = this.selectedBags.filter(p => !allBagPaths.includes(p));
        }
        
        this.updateBagCount();
        this.renderBagTree(this.treeData);
    }

    toggleBagSelection(path) {
        const idx = this.selectedBags.indexOf(path);
        if (idx >= 0) {
            this.selectedBags.splice(idx, 1);
        } else {
            this.selectedBags.push(path);
        }
        this.updateBagCount();
        this.renderBagTree(this.treeData);
    }

    updateBagCount() {
        document.getElementById('batch-bag-count').textContent = `已选 ${this.selectedBags.length} 个`;
    }

    /**
     * Bag 搜索
     */
    onBagSearchInput(keyword) {
        const statusEl = document.getElementById('batch-search-status');
        const selectBtn = document.getElementById('batch-select-search-btn');
        
        if (!keyword.trim()) {
            this.searchKeywords = [];
            this.isSearching = false;
            statusEl.textContent = '';
            selectBtn.style.display = 'none';
            this.renderBagTree(this.treeData);
            return;
        }
        
        this.searchKeywords = keyword.toLowerCase().split(/[\s,;，；]+/).filter(k => k);
        this.isSearching = true;
        
        // 过滤并自动展开
        const filtered = this._filterTree(this.treeData, this.searchKeywords);
        const matchCount = this._countBags(filtered);
        
        // 更新状态显示
        const keywordDisplay = this.searchKeywords.length > 1 ? `（${this.searchKeywords.length} 个关键词）` : '';
        statusEl.textContent = `找到 ${matchCount} 个匹配${keywordDisplay}`;
        selectBtn.style.display = matchCount > 0 ? 'inline-block' : 'none';
        
        // 自动展开所有匹配的文件夹
        this._autoExpandFilteredTree(filtered);
        
        this.renderBagTree(filtered);
    }

    /** 自动展开过滤后树的所有节点 */
    _autoExpandFilteredTree(nodes, parentPath = '') {
        for (const node of nodes) {
            const nodePath = parentPath ? `${parentPath}/${node.name}` : node.name;
            if (!node.is_bag && node.children && node.children.length > 0) {
                this.expandedGroups.add(nodePath);
                this._autoExpandFilteredTree(node.children, nodePath);
            }
        }
    }

    /** 选中所有搜索结果 */
    selectAllSearchResults() {
        if (!this.isSearching || !this.searchKeywords.length) return;
        
        const matchedPaths = this._collectMatchedBagPaths(this.treeData, this.searchKeywords);
        for (const path of matchedPaths) {
            if (!this.selectedBags.includes(path)) {
                this.selectedBags.push(path);
            }
        }
        
        this.updateBagCount();
        // 重新渲染过滤后的树
        const filtered = this._filterTree(this.treeData, this.searchKeywords);
        this.renderBagTree(filtered);
        
        app.showMessage(`已选中 ${matchedPaths.length} 个搜索结果`, 'success');
    }

    /** 收集所有匹配关键词的 bag 路径 */
    _collectMatchedBagPaths(nodes, keywords) {
        const paths = [];
        for (const node of nodes) {
            if (node.is_bag) {
                const match = keywords.some(k => node.name.toLowerCase().includes(k));
                if (match) {
                    paths.push(node.path);
                }
            } else if (node.children) {
                paths.push(...this._collectMatchedBagPaths(node.children, keywords));
            }
        }
        return paths;
    }

    _filterTree(nodes, keywords) {
        const result = [];
        for (const node of nodes) {
            if (node.is_bag) {
                const match = keywords.some(k => node.name.toLowerCase().includes(k));
                if (match) {
                    result.push(node);
                }
            } else {
                const filteredChildren = this._filterTree(node.children || [], keywords);
                if (filteredChildren.length > 0) {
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

    _countBags(nodes) {
        let count = 0;
        for (const n of nodes) {
            if (n.is_bag) count++;
            else count += this._countBags(n.children || []);
        }
        return count;
    }

    /**
     * 提示词选择变更
     */
    onPromptCheckChange(checkbox) {
        const key = checkbox.value;
        if (checkbox.checked) {
            if (!this.selectedPrompts.includes(key)) {
                this.selectedPrompts.push(key);
            }
        } else {
            this.selectedPrompts = this.selectedPrompts.filter(k => k !== key);
        }
        document.getElementById('batch-prompt-count').textContent = `已选 ${this.selectedPrompts.length} 个`;
    }

    /**
     * 分批策略变更
     */
    onStrategyChange() {
        const strategy = document.querySelector('input[name="batch-strategy"]:checked')?.value;
        const countConfig = document.getElementById('batch-count-config');
        countConfig.style.display = strategy === 'by_count' ? 'block' : 'none';
    }

    setBatchCreatingState(creating, message = '') {
        const createBtn = document.getElementById('batch-create-btn');
        const previewBtn = document.getElementById('batch-preview-btn');
        const progressEl = document.getElementById('batch-create-progress');
        if (createBtn) {
            createBtn.disabled = creating;
            createBtn.textContent = creating ? '创建中...' : '创建批量任务';
        }
        if (previewBtn) previewBtn.disabled = creating;
        if (progressEl) {
            progressEl.style.display = message ? 'block' : 'none';
            progressEl.textContent = message || '';
        }
    }

    async refreshStorageSpaceOnly() {
        try {
            const result = await api.queryStorageSpace();
            const html = `
                <div class="space-info-grid">
                    <div class="space-info-item">
                        <div class="space-info-value">${result.total_gb || '-'} GB</div>
                        <div class="space-info-label">总空间</div>
                    </div>
                    <div class="space-info-item">
                        <div class="space-info-value">${result.available_gb || '-'} GB</div>
                        <div class="space-info-label">可用空间</div>
                    </div>
                    <div class="space-info-item">
                        <div class="space-info-value">${result.used_gb || '-'} GB</div>
                        <div class="space-info-label">已用空间</div>
                    </div>
                </div>
            `;
            const el = document.getElementById('storage-space-info');
            if (el) {
                el.innerHTML = html;
            }
        } catch (e) {
            const el = document.getElementById('storage-space-info');
            if (el) {
                el.innerHTML = `<div class="error-hint">空间查询失败: ${e.message}</div>`;
            }
        }
    }

    /**
     * 预览分批方案
     */
    async previewPlan() {
        const modelSel = this.getModelSelection();
        const imgInput = document.getElementById('batch-img-input')?.value || 'stitching';
        if (this.selectedBags.length === 0) {
            app.showMessage('请选择 Bag', 'error');
            return;
        }
        if (this.selectedPrompts.length === 0) {
            app.showMessage('请选择提示词', 'error');
            return;
        }
        if (!modelSel.llmEngines.length) {
            app.showMessage('请选择 LLM 引擎', 'error');
            return;
        }
        if (!modelSel.vitEngines.length) {
            app.showMessage('请选择 VIT 引擎', 'error');
            return;
        }

        const prompts = this.selectedPrompts.map(key => {
            const p = this.promptsData.find(x => x.key === key);
            return p ? { key: p.key, type: p.type, text: p.text } : null;
        }).filter(x => x);

        const strategy = document.querySelector('input[name="batch-strategy"]:checked')?.value || 'by_space';
        const bagsPerBatch = parseInt(document.getElementById('batch-per-count')?.value) || 10;

        try {
            const previewPanel = document.getElementById('batch-preview-result-panel');
            if (previewPanel) {
                previewPanel.style.display = 'flex';
            }
            document.getElementById('batch-preview-stats').innerHTML = '<div class="loading-hint">计算中...</div>';
            
            const result = await api.previewBatchPlan({
                llm_engines: modelSel.llmEngines,
                vit_engines: modelSel.vitEngines,
                img_input: imgInput,
                bags: this.selectedBags,
                prompts: prompts,
                batch_strategy: strategy,
                bags_per_batch: bagsPerBatch,
                reserve_space_gb: 5,  // 预留5GB空间
            });

            this.previewResult = result;
            this.renderPreview(result);
        } catch (e) {
            app.showMessage('预览失败: ' + e.message, 'error');
        }
    }

    /**
     * 渲染预览结果
     */
    renderPreview(result) {
        const setHtml = (id, html) => {
            const el = document.getElementById(id);
            if (el) el.innerHTML = html;
        };
        // 空间信息
        let spaceHtml = '<div class="loading-hint">暂无空间数据</div>';
        if (result.space_info && result.space_info.available_gb) {
            spaceHtml = `
                <div class="space-info-grid">
                    <div class="space-info-item">
                        <div class="space-info-value">${result.space_info.total_gb || '-'} GB</div>
                        <div class="space-info-label">总空间</div>
                    </div>
                    <div class="space-info-item">
                        <div class="space-info-value">${result.space_info.available_gb || '-'} GB</div>
                        <div class="space-info-label">可用</div>
                    </div>
                    <div class="space-info-item">
                        <div class="space-info-value">${result.space_info.existing_bags?.length || 0}</div>
                        <div class="space-info-label">已有 Bag</div>
                    </div>
                </div>
            `;
        }
        setHtml('batch-space-info', spaceHtml);
        setHtml('storage-space-info', spaceHtml);

        // 统计信息
        const stats = result.stats || {};
        const statsHtml = `
            <div class="space-info-grid">
                <div class="space-info-item">
                    <div class="space-info-value">${stats.total_tasks || 0}</div>
                    <div class="space-info-label">总任务数</div>
                </div>
                <div class="space-info-item">
                    <div class="space-info-value">${stats.estimated_batches || 0}</div>
                    <div class="space-info-label">预估批次</div>
                </div>
                <div class="space-info-item">
                    <div class="space-info-value">${stats.total_model_combos || 1}</div>
                    <div class="space-info-label">模型组合</div>
                </div>
            </div>
        `;
        setHtml('batch-preview-stats', statsHtml);
        setHtml('storage-preview-stats', statsHtml);

        // 执行计划
        const plan = result.execution_plan || [];
        if (plan.length === 0) {
            setHtml('batch-plan-list', '<div class="empty-hint">无执行计划</div>');
            setHtml('storage-plan-list', '<div class="empty-hint">无执行计划</div>');
        } else {
            const planHtml = plan.map((item, idx) => `
                <div class="plan-item">
                    <span class="plan-index">${idx + 1}</span>
                    <span class="plan-prompt">${item.prompt_key}</span>
                    <span class="plan-prompt">${(item.llm_engine || '-').replace(/^llm_/, '')}/${(item.vit_engine || '-').replace(/^vit_/, '')}</span>
                    <span class="plan-bags">${item.bags_count} Bag</span>
                </div>
            `).join('');
            setHtml('batch-plan-list', planHtml);
            setHtml('storage-plan-list', planHtml);
        }
    }

    togglePreviewCard(cardId, btn) {
        const card = document.getElementById(cardId);
        if (!card) return;
        const collapsed = card.classList.toggle('collapsed');
        if (btn) {
            btn.textContent = collapsed ? '展开' : '折叠';
        }
    }

    /**
     * 创建批量任务
     */
    async createBatch() {
        const modelSel = this.getModelSelection();
        const llmEngine = modelSel.llmEngine;
        const vitEngine = modelSel.vitEngine;
        const imgInput = document.getElementById('batch-img-input')?.value || 'stitching';

        if (!modelSel.llmEngines.length) {
            app.showMessage('请选择 LLM 引擎', 'error');
            return;
        }
        if (!modelSel.vitEngines.length) {
            app.showMessage('请选择 VIT 引擎', 'error');
            return;
        }
        if (this.selectedBags.length === 0) {
            app.showMessage('请选择 Bag', 'error');
            return;
        }
        if (this.selectedPrompts.length === 0) {
            app.showMessage('请选择提示词', 'error');
            return;
        }

        const prompts = this.selectedPrompts.map(key => {
            const p = this.promptsData.find(x => x.key === key);
            return p ? { key: p.key, type: p.type, text: p.text } : null;
        }).filter(x => x);

        const strategy = document.querySelector('input[name="batch-strategy"]:checked')?.value || 'by_space';
        const bagsPerBatch = parseInt(document.getElementById('batch-per-count')?.value) || 10;
        const autoCleanup = document.getElementById('batch-auto-cleanup')?.checked ?? true;
        const autoPostprocess = document.getElementById('batch-auto-postprocess')?.checked ?? true;

        const okCreate = await window.appConfirm(`确定创建批量任务?\n\n${this.selectedBags.length} 个 Bag x ${prompts.length} 个提示词 x ${modelSel.comboCount} 个模型组合`, { title: '创建批量任务' });
        if (!okCreate) {
            return;
        }

        try {
            this.setBatchCreatingState(true, '正在创建批量任务：生成执行计划并启动队列，请稍候...');
            const result = await api.createBatchQueue({
                llm_engine: llmEngine,
                vit_engine: vitEngine,
                llm_engines: modelSel.llmEngines,
                vit_engines: modelSel.vitEngines,
                img_input: imgInput,
                bags: this.selectedBags,
                prompts: prompts,
                batch_strategy: strategy,
                bags_per_batch: bagsPerBatch,
                auto_cleanup: autoCleanup,
                auto_postprocess: autoPostprocess,
                auto_start: true,
            });

            if (result.batch_id) {
                this.setBatchCreatingState(true, `批量任务已创建：${result.batch_id}，正在拉取实时进度...`);
                app.showMessage(`批量任务已创建: ${result.batch_id}`, 'success');
                await this.refreshBatchList();
                setTimeout(() => this.refreshBatchList(), 1200);
                setTimeout(() => this.setBatchCreatingState(false, ''), 1800);
            } else {
                this.setBatchCreatingState(false, '');
                app.showMessage('创建失败: ' + (result.error || '未知错误'), 'error');
            }
        } catch (e) {
            this.setBatchCreatingState(false, '');
            app.showMessage('创建失败: ' + e.message, 'error');
        }
    }

    /**
     * 刷新批量任务列表
     */
    async refreshBatchList() {
        try {
            const data = await api.listBatchQueues();
            const batches = data.batches || [];
            
            const container = document.getElementById('batch-queue-list');
            if (batches.length === 0) {
                container.innerHTML = '<div class="empty-hint">暂无批量任务</div>';
                return;
            }

            container.innerHTML = batches.map(b => `
                <div class="batch-queue-item">
                    <div class="batch-queue-header">
                        <span class="batch-queue-id">${b.batch_id}</span>
                        <span class="status-badge ${this._getStatusClass(b.status)}">${this._getStatusText(b.status)}</span>
                    </div>
                    <div class="batch-queue-progress">
                        <div class="progress-bar-bg">
                            <div class="progress-bar-fill" style="width: ${b.progress_percent || 0}%"></div>
                        </div>
                    </div>
                    <div class="batch-queue-stats">
                        <span>进度: ${b.completed_tasks || 0}/${b.total_tasks || 0}</span>
                        <span>失败: ${b.failed_tasks || 0}</span>
                        <span>创建: ${b.created_at || '-'}</span>
                    </div>
                    <div class="batch-queue-actions">
                        ${this._renderBatchActions(b)}
                    </div>
                </div>
            `).join('');
        } catch (e) {
            console.error('刷新批量任务列表失败:', e);
        }
    }

    _getStatusClass(status) {
        const map = {
            'running': 'running',
            'completed': 'completed',
            'failed': 'failed',
            'paused': 'paused',
            'cancelled': 'cancelled',
            'created': 'created',
        };
        return map[status] || '';
    }

    _getStatusText(status) {
        const map = {
            'running': '运行中',
            'completed': '已完成',
            'failed': '失败',
            'paused': '已暂停',
            'cancelled': '已取消',
            'created': '已创建',
        };
        return map[status] || status;
    }

    _renderBatchActions(batch) {
        const actions = [];
        
        if (batch.status === 'running') {
            actions.push(`<button class="btn btn-secondary btn-sm" onclick="batchScheduler.controlBatch('${batch.batch_id}', 'pause')">暂停</button>`);
            actions.push(`<button class="btn btn-danger btn-sm" onclick="batchScheduler.controlBatch('${batch.batch_id}', 'cancel')">取消</button>`);
        } else if (batch.status === 'paused') {
            actions.push(`<button class="btn btn-primary btn-sm" onclick="batchScheduler.controlBatch('${batch.batch_id}', 'resume')">继续</button>`);
            actions.push(`<button class="btn btn-danger btn-sm" onclick="batchScheduler.controlBatch('${batch.batch_id}', 'cancel')">取消</button>`);
        }
        
        actions.push(`<button class="btn btn-secondary btn-sm" onclick="batchScheduler.viewBatchDetail('${batch.batch_id}')">详情</button>`);
        
        return actions.join('');
    }

    /**
     * 控制批量任务
     */
    async controlBatch(batchId, action) {
        const actionText = { pause: '暂停', resume: '继续', cancel: '取消' }[action];
        const okControl = await window.appConfirm(`确定${actionText}批量任务 ${batchId}?`, { title: `${actionText}批量任务` });
        if (!okControl) {
            return;
        }

        try {
            const result = await api.controlBatchQueue(batchId, action);
            if (result.success) {
                app.showMessage(`批量任务已${actionText}`, 'success');
                this.refreshBatchList();
            } else {
                app.showMessage(result.error || '操作失败', 'error');
            }
        } catch (e) {
            app.showMessage('操作失败: ' + e.message, 'error');
        }
    }

    /**
     * 查看批量任务详情
     */
    async viewBatchDetail(batchId) {
        this.currentDetailBatchId = batchId;
        const modal = document.getElementById('batch-detail-modal');
        modal.style.display = 'flex';
        
        // 先显示加载状态
        document.getElementById('batch-detail-id').textContent = batchId;
        document.getElementById('batch-detail-status').textContent = '加载中...';
        document.getElementById('batch-detail-plan-list').innerHTML = '<div class="loading-hint">加载中...</div>';
        
        await this.refreshBatchDetail();
    }

    /**
     * 刷新批量任务详情
     */
    async refreshBatchDetail() {
        if (!this.currentDetailBatchId) return;
        
        try {
            const result = await api.getBatchStatus(this.currentDetailBatchId);
            this.renderBatchDetail(result);
        } catch (e) {
            app.showMessage('获取详情失败: ' + e.message, 'error');
        }
    }

    /**
     * 渲染批量任务详情
     */
    renderBatchDetail(data) {
        // 基本信息
        document.getElementById('batch-detail-id').textContent = data.batch_id;
        
        const statusBadge = document.getElementById('batch-detail-status');
        const statusMap = {
            'created': '已创建',
            'running': '运行中',
            'paused': '已暂停',
            'completed': '已完成',
            'failed': '失败',
            'cancelled': '已取消'
        };
        statusBadge.textContent = statusMap[data.status] || data.status;
        statusBadge.className = `status-badge ${data.status}`;
        
        // 统计
        document.getElementById('batch-detail-completed').textContent = data.completed_tasks || 0;
        document.getElementById('batch-detail-total').textContent = data.total_tasks || 0;
        document.getElementById('batch-detail-failed').textContent = data.failed_tasks || 0;
        
        // 时间
        document.getElementById('batch-detail-time').textContent = 
            `创建: ${data.created_at || '-'} | 更新: ${data.updated_at || '-'}`;
        
        // 当前任务进度（传输/推理/处理）
        const currentTaskSection = document.getElementById('batch-current-task-section');
        const currentTask = data.execution_plan?.[data.current_index];
        
        if (data.status === 'running' && currentTask) {
            currentTaskSection.style.display = 'block';
            this.renderCurrentTaskStages(currentTask);
            
            const taskInfo = document.getElementById('batch-current-task-info');
            const imgTextMap = { front_far: 'front_far (前远视)', front_wide: 'front_wide (前广角)', stitching: 'stitching (拼接)' };
            const imgText = imgTextMap[currentTask.img_input || data.config?.img_input || 'stitching'] || 'stitching (拼接)';
            taskInfo.textContent = `任务 ${data.current_index + 1}/${data.total_tasks}: ${currentTask.prompt_key} (${currentTask.bags_count} 个 Bag, ${imgText})`;
        } else {
            currentTaskSection.style.display = 'none';
        }
        
        // 执行计划列表
        const planList = document.getElementById('batch-detail-plan-list');
        if (!data.execution_plan || data.execution_plan.length === 0) {
            planList.innerHTML = '<div class="loading-hint">无执行计划</div>';
            return;
        }
        
        let html = '';
        data.execution_plan.forEach((task, idx) => {
            let itemClass = '';
            let statusText = '等待中';
            const isRunningCurrent = data.status === 'running' && idx === data.current_index;
            
            if (task.status === 'completed') {
                itemClass = 'done';
                statusText = '已完成';
            } else if (task.status === 'failed') {
                itemClass = 'failed';
                statusText = '失败';
            } else if (task.status === 'running' || isRunningCurrent) {
                itemClass = 'current';
                statusText = '进行中';
            }
            
            html += `
                <div class="batch-plan-item ${itemClass}">
                    <div class="plan-item-index">${idx + 1}</div>
                    <div class="plan-item-info">
                        <div class="plan-item-prompt">${task.prompt_key}</div>
                        <div class="plan-item-bags">${(task.llm_engine || '-').replace(/^llm_/, '')}/${(task.vit_engine || '-').replace(/^vit_/, '')} · ${task.bags_count} 个 Bag · ${(task.img_input || data.config?.img_input || 'stitching') === 'front_far' ? 'front_far (前远视)' : (task.img_input || data.config?.img_input || 'stitching') === 'front_wide' ? 'front_wide (前广角)' : 'stitching (拼接)'}</div>
                    </div>
                    <div class="plan-item-status">${statusText}</div>
                </div>
            `;
        });
        planList.innerHTML = html;
    }

    /**
     * 渲染当前任务的阶段进度
     */
    renderCurrentTaskStages(task) {
        const stageTransfer = document.getElementById('stage-transfer');
        const stageInference = document.getElementById('stage-inference');
        const stageProcess = document.getElementById('stage-process');
        
        // 根据任务状态判断当前阶段
        // task.status: pending, running, completed, failed
        // 额外字段: task.stage (transfer/inference/process)
        const stage = task.stage || 'transfer';
        
        // 重置状态
        [stageTransfer, stageInference, stageProcess].forEach(el => {
            el.className = 'stage-item';
        });
        
        if (task.status === 'completed') {
            stageTransfer.classList.add('done');
            stageInference.classList.add('done');
            stageProcess.classList.add('done');
            document.getElementById('stage-transfer-status').textContent = '完成';
            document.getElementById('stage-inference-status').textContent = '完成';
            document.getElementById('stage-process-status').textContent = '完成';
        } else if (task.status === 'failed') {
            if (stage === 'transfer') {
                stageTransfer.classList.add('error');
                document.getElementById('stage-transfer-status').textContent = '失败';
            } else if (stage === 'inference') {
                stageTransfer.classList.add('done');
                stageInference.classList.add('error');
                document.getElementById('stage-transfer-status').textContent = '完成';
                document.getElementById('stage-inference-status').textContent = '失败';
            } else {
                stageTransfer.classList.add('done');
                stageInference.classList.add('done');
                stageProcess.classList.add('error');
                document.getElementById('stage-transfer-status').textContent = '完成';
                document.getElementById('stage-inference-status').textContent = '完成';
                document.getElementById('stage-process-status').textContent = '失败';
            }
        } else if (task.status === 'running') {
            if (stage === 'transfer') {
                stageTransfer.classList.add('active');
                document.getElementById('stage-transfer-status').textContent = '传输中...';
                document.getElementById('stage-inference-status').textContent = '等待中';
                document.getElementById('stage-process-status').textContent = '等待中';
            } else if (stage === 'inference') {
                stageTransfer.classList.add('done');
                stageInference.classList.add('active');
                document.getElementById('stage-transfer-status').textContent = '完成';
                document.getElementById('stage-inference-status').textContent = '推理中...';
                document.getElementById('stage-process-status').textContent = '等待中';
            } else if (stage === 'process') {
                stageTransfer.classList.add('done');
                stageInference.classList.add('done');
                stageProcess.classList.add('active');
                document.getElementById('stage-transfer-status').textContent = '完成';
                document.getElementById('stage-inference-status').textContent = '完成';
                document.getElementById('stage-process-status').textContent = '处理中...';
            }
        } else {
            document.getElementById('stage-transfer-status').textContent = '等待中';
            document.getElementById('stage-inference-status').textContent = '等待中';
            document.getElementById('stage-process-status').textContent = '等待中';
        }
    }

    /**
     * 关闭批量任务详情弹窗
     */
    closeBatchDetailModal() {
        document.getElementById('batch-detail-modal').style.display = 'none';
        this.currentDetailBatchId = null;
    }

    // ========== 域控数据管理 ==========

    /**
     * 刷新域控数据列表
     */
    async refreshStorageBags() {
        const listEl = document.getElementById('storage-bags-list');
        const infoEl = document.getElementById('storage-bags-info');
        
        listEl.innerHTML = '<div class="loading-hint">加载中...</div>';
        
        try {
            const result = await api.listStorageBags();

            const bags = result.bags || [];
            const bagCount = typeof result.bag_count === 'number' ? result.bag_count : bags.length;
            const status = result.status || (result.error ? 'error' : (bagCount === 0 ? 'empty' : 'success'));
            const meta = result.request_meta || {};
            const endpointText = meta.endpoint || '/api/v1/storage/bags';
            const methodText = meta.method || 'GET';
            infoEl.innerHTML = `路径: ${result.path || '-'} | 接口: ${methodText} ${endpointText} | 共 ${bagCount} 个 Bag | 占用 ${result.total_size_gb || 0} GB`;

            if (status === 'error') {
                listEl.innerHTML = `<div class="error-hint">${result.message || result.error || '请求失败'}</div>`;
                return;
            }

            if (status === 'empty' || bagCount === 0) {
                listEl.innerHTML = `<div class="empty-hint">${result.message || '目录为空'}</div>`;
                return;
            }
            
            // 渲染列表
            let html = '<div class="storage-bag-header"><label><input type="checkbox" id="select-all-bags" onchange="batchScheduler.toggleSelectAllBags()"> 全选</label></div>';
            bags.forEach(bag => {
                html += `
                    <div class="storage-bag-item">
                        <label class="storage-bag-checkbox">
                            <input type="checkbox" class="bag-checkbox" value="${bag.name}" onchange="batchScheduler.updateDeleteButton()">
                        </label>
                        <div class="storage-bag-info">
                            <div class="storage-bag-name" title="${bag.name}">${this.truncateBagName(bag.name)}</div>
                            <div class="storage-bag-meta">${bag.file_count} 文件 | ${bag.size_mb} MB</div>
                        </div>
                        <button class="btn btn-danger btn-xs" onclick="batchScheduler.deleteSingleBag('${bag.name}')">删除</button>
                    </div>
                `;
            });
            listEl.innerHTML = html;
            
        } catch (e) {
            listEl.innerHTML = `<div class="error-hint">加载失败: ${e.message}</div>`;
        }
    }

    /**
     * 截断 Bag 名称显示
     */
    truncateBagName(name) {
        if (name.length > 40) {
            return name.substring(0, 20) + '...' + name.substring(name.length - 15);
        }
        return name;
    }

    /**
     * 全选/取消全选
     */
    toggleSelectAllBags() {
        const selectAll = document.getElementById('select-all-bags');
        const checkboxes = document.querySelectorAll('.bag-checkbox');
        checkboxes.forEach(cb => cb.checked = selectAll.checked);
        this.updateDeleteButton();
    }

    /**
     * 更新删除按钮状态
     */
    updateDeleteButton() {
        const checkboxes = document.querySelectorAll('.bag-checkbox:checked');
        const deleteBtn = document.getElementById('delete-bags-btn');
        deleteBtn.disabled = checkboxes.length === 0;
        
        if (checkboxes.length > 0) {
            deleteBtn.textContent = `删除选中 (${checkboxes.length})`;
        } else {
            deleteBtn.textContent = '删除选中';
        }
    }

    /**
     * 删除选中的 Bag
     */
    async deleteSelectedBags() {
        const checkboxes = document.querySelectorAll('.bag-checkbox:checked');
        const bagNames = Array.from(checkboxes).map(cb => cb.value);
        
        if (bagNames.length === 0) {
            app.showMessage('请先选择要删除的 Bag', 'warning');
            return;
        }
        
        const okDeleteMulti = await window.appConfirm(`确定删除选中的 ${bagNames.length} 个 Bag？此操作不可恢复！`, { title: '批量删除 Bag' });
        if (!okDeleteMulti) {
            return;
        }
        
        try {
            const result = await api.deleteStorageBags(bagNames);
            if (result.success) {
                app.showMessage(`已删除 ${result.deleted_count} 个 Bag，释放 ${result.freed_space_gb} GB`, 'success');
                this.refreshStorageBags();
            } else {
                app.showMessage('删除失败: ' + (result.error || '部分删除失败'), 'error');
            }
        } catch (e) {
            app.showMessage('删除失败: ' + e.message, 'error');
        }
    }

    /**
     * 删除单个 Bag
     */
    async deleteSingleBag(bagName) {
        const okDeleteSingle = await window.appConfirm(`确定删除 ${bagName}？`, { title: '删除 Bag' });
        if (!okDeleteSingle) {
            return;
        }
        
        try {
            const result = await api.deleteStorageBags([bagName]);
            if (result.success) {
                app.showMessage(`已删除，释放 ${result.freed_space_gb} GB`, 'success');
                this.refreshStorageBags();
            } else {
                app.showMessage('删除失败', 'error');
            }
        } catch (e) {
            app.showMessage('删除失败: ' + e.message, 'error');
        }
    }
}

// 全局实例
const batchScheduler = new BatchScheduler();
