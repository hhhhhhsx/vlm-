/**
 * VLM 评测系统 API 封装
 */
class VLMApi {
    constructor(baseUrl) {
        this.baseUrl = baseUrl || CONFIG.API_BASE_URL;
        this.promptBaseUrl = CONFIG.PROMPT_API_BASE_URL || this.baseUrl;
    }

    /**
     * 发送请求
     */
    async request(endpoint, options = {}, baseUrl = this.baseUrl) {
        const url = `${baseUrl}${endpoint}`;
        const defaultOptions = {
            headers: {
                'Content-Type': 'application/json',
            },
        };
        
        try {
            const response = await fetch(url, { ...defaultOptions, ...options });
            const data = await response.json();
            if (!response.ok) {
                throw new Error(data.error || `HTTP ${response.status}: ${response.statusText}`);
            }
            return data;
        } catch (error) {
            console.error(`API 请求失败: ${endpoint}`, error);
            throw error;
        }
    }

    /**
     * 获取可用模型列表
     */
    async getModels() {
        return this.request('/api/v1/config/models');
    }

    /**
     * 获取可用 LLM/VIT 引擎列表
     */
    async getModules() {
        return this.request('/api/v1/config/modules');
    }

    /**
     * 获取可用数据集列表
     */
    async getDatasets() {
        return this.request('/api/v1/config/datasets');
    }

    /**
     * 获取本地 Bag 列表 (/VLM/03_png)
     */
    async getLocalBags() {
        return this.request('/api/v1/config/local_bags');
    }

    /**
     * 获取预设提示词列表
     */
    async getPrompts() {
        return this.request('/api/v1/config/prompts', {}, this.promptBaseUrl);
    }

    /**
     * 新增提示词模板
     */
    async addPrompt(promptData) {
        return this.request('/api/v1/config/prompts', {
            method: 'POST',
            body: JSON.stringify(promptData),
        }, this.promptBaseUrl);
    }

    async updatePrompt(key, promptData) {
        return this.request(`/api/v1/config/prompts/${encodeURIComponent(key)}`, {
            method: 'PUT',
            body: JSON.stringify(promptData),
        }, this.promptBaseUrl);
    }

    async deletePrompt(key) {
        return this.request(`/api/v1/config/prompts/${encodeURIComponent(key)}`, {
            method: 'DELETE',
        }, this.promptBaseUrl);
    }

    async checkHealth() {
        await this.request('/api/v1/health');
        return true;
    }

    async checkPromptHealth() {
        await this.request('/api/v1/health', {}, this.promptBaseUrl);
        return true;
    }

    /**
     * 创建评测任务
     */
    async createTask(config) {
        return this.request('/api/v1/eval/create', {
            method: 'POST',
            body: JSON.stringify(config),
        });
    }

    /**
     * 创建评测任务 (流式进度)
     * @param {Object} config - 任务配置
     * @param {Function} onProgress - 进度回调 (progress) => void
     * @returns {Promise<Object>} 最终结果
     */
    async createTaskStream(config, onProgress) {
        const url = `${this.baseUrl}/api/v1/eval/create_stream`;
        const response = await fetch(url, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(config),
        });

        if (!response.ok) {
            const error = await response.json();
            throw new Error(error.error || `HTTP ${response.status}`);
        }

        const reader = response.body.getReader();
        const decoder = new TextDecoder();
        let finalResult = null;
        let buffer = '';

        while (true) {
            const { done, value } = await reader.read();
            if (done) break;

            buffer += decoder.decode(value, { stream: true });
            const lines = buffer.split('\n');
            buffer = lines.pop(); // 保留最后一个不完整的行

            for (const line of lines) {
                if (line.startsWith('data: ')) {
                    try {
                        const data = JSON.parse(line.slice(6));
                        if (onProgress) onProgress(data);
                        if (data.result) finalResult = data.result;
                    } catch (e) {
                        console.warn('解析进度数据失败:', line, e);
                    }
                }
            }
        }

        return finalResult;
    }

    /**
     * 获取任务列表
     */
    async getTaskList() {
        return this.request('/api/v1/results/list');
    }

    /**
     * 获取任务状态
     */
    async getTaskStatus(taskId) {
        return this.request(`/api/v1/results/${taskId}/status`);
    }

    /**
     * 获取任务指标
     */
    async getTaskMetrics(taskId) {
        return this.request(`/api/v1/results/${taskId}/metrics`);
    }

    /**
     * 触发后处理 (下载结果 → 评测指标 → [可选]Bag统计)
     */
    async processTask(taskId, runBagStats = false) {
        return this.request(`/api/v1/results/${taskId}/process`, {
            method: 'POST',
            body: JSON.stringify({ run_bag_stats: runBagStats }),
        });
    }

    /**
     * 触发后处理 (流式进度)
     * @param {string} taskId
     * @param {boolean} runBagStats
     * @param {Function} onProgress - 进度回调 (data) => void
     * @returns {Promise<Object|null>} 最终结果
     */
    async processTaskStream(taskId, runBagStats, onProgress) {
        const url = `${this.baseUrl}/api/v1/results/${taskId}/process_stream`;
        const response = await fetch(url, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ run_bag_stats: runBagStats }),
        });

        if (!response.ok) {
            const error = await response.json();
            throw new Error(error.error || `HTTP ${response.status}`);
        }

        const reader = response.body.getReader();
        const decoder = new TextDecoder();
        let finalResult = null;
        let buffer = '';

        while (true) {
            const { done, value } = await reader.read();
            if (done) break;

            buffer += decoder.decode(value, { stream: true });
            const lines = buffer.split('\n');
            buffer = lines.pop();

            for (const line of lines) {
                if (line.startsWith('data: ')) {
                    try {
                        const data = JSON.parse(line.slice(6));
                        if (onProgress) onProgress(data);
                        if (data.result) finalResult = data.result;
                    } catch (e) {
                        console.warn('解析进度数据失败:', line, e);
                    }
                }
            }
        }

        return finalResult;
    }

    /**
     * 获取推理进度（SSH读取域控日志）
     */
    async getInferenceProgress(taskId, lines = 50) {
        return this.request(`/api/v1/results/${taskId}/progress?lines=${lines}`);
    }

    /**
     * 停止正在运行的任务
     */
    async stopTask(taskId) {
        try {
            return await this.request(`/api/v1/results/${taskId}/stop`, {
                method: 'POST',
            });
        } catch (e) {
            return this.request(`/api/v1/results/${taskId}/stop`, {
                method: 'POST',
            }, this.promptBaseUrl);
        }
    }

    async deleteTask(taskId, forceStop = true) {
        try {
            return await this.request(`/api/v1/results/${taskId}/delete`, {
                method: 'POST',
                body: JSON.stringify({ force_stop: forceStop }),
            });
        } catch (e) {
            return this.request(`/api/v1/results/${taskId}/delete`, {
                method: 'POST',
                body: JSON.stringify({ force_stop: forceStop }),
            }, this.promptBaseUrl);
        }
    }

    /**
     * 获取下载链接
     */
    getDownloadUrl(taskId) {
        return `${this.baseUrl}/api/v1/results/${taskId}/download`;
    }

    /**
     * 下载结果包
     */
    downloadPackage(taskId) {
        window.location.href = this.getDownloadUrl(taskId);
    }

    // ========== RosBag 提取相关 API ==========

    /**
     * 启动 RosBag 图片提取任务
     */
    async startRosbagExtract(mode, path) {
        return this.request('/api/v1/rosbag/extract', {
            method: 'POST',
            body: JSON.stringify({ mode, path }),
        });
    }

    /**
     * 获取 RosBag 提取任务进度
     */
    async getExtractProgress(taskId, lines = 100) {
        return this.request(`/api/v1/rosbag/extract/${taskId}/progress?lines=${lines}`);
    }

    /**
     * 停止 RosBag 提取任务
     */
    async stopExtract(taskId) {
        return this.request(`/api/v1/rosbag/extract/${taskId}/stop`, {
            method: 'POST',
        });
    }

    // ========== 批量调度相关 API ==========

    /**
     * 查询域控磁盘空间
     */
    async queryStorageSpace() {
        return this.request('/api/v1/storage/space');
    }

    /**
     * 清理域控远程数据
     */
    async cleanupRemoteData(paths, dryRun = false) {
        return this.request('/api/v1/storage/cleanup', {
            method: 'POST',
            body: JSON.stringify({ paths, dry_run: dryRun }),
        });
    }

    /**
     * 列出域控数据目录中的所有 Bag
     */
    async listStorageBags() {
        return this.request('/api/v1/storage/bags');
    }

    /**
     * 删除域控数据目录中的指定 Bag
     */
    async deleteStorageBags(bagNames) {
        return this.request('/api/v1/storage/bags/delete', {
            method: 'POST',
            body: JSON.stringify({ bags: bagNames }),
        });
    }

    /**
     * 预览批量计划
     */
    async previewBatchPlan(config) {
        return this.request('/api/v1/batch/preview', {
            method: 'POST',
            body: JSON.stringify(config),
        }, this.promptBaseUrl);
    }

    /**
     * 创建批量队列
     */
    async createBatchQueue(config) {
        return this.request('/api/v1/batch/create', {
            method: 'POST',
            body: JSON.stringify(config),
        }, this.promptBaseUrl);
    }

    /**
     * 获取所有批量队列
     */
    async listBatchQueues() {
        return this.request('/api/v1/batch/list', {}, this.promptBaseUrl);
    }

    /**
     * 获取批量队列状态
     */
    async getBatchStatus(batchId) {
        return this.request(`/api/v1/batch/${batchId}/status`, {}, this.promptBaseUrl);
    }

    /**
     * 获取批量队列进度
     */
    async getBatchProgress(batchId) {
        return this.request(`/api/v1/batch/${batchId}/progress`, {}, this.promptBaseUrl);
    }

    /**
     * 控制批量队列 (pause/resume/cancel)
     */
    async controlBatchQueue(batchId, action) {
        return this.request(`/api/v1/batch/${batchId}/control`, {
            method: 'POST',
            body: JSON.stringify({ action }),
        }, this.promptBaseUrl);
    }
}

// 全局 API 实例
const api = new VLMApi();
