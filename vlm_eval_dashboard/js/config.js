/**
 * VLM 评测系统配置
 */
const CONFIG = {
    // Ubuntu 后端服务器地址 (通过 SSH 隧道转发到本地)
    API_BASE_URL: 'http://localhost:5001',
    PROMPT_API_BASE_URL: 'http://localhost:5001',
    
    // 轮询间隔 (毫秒)
    POLL_INTERVAL: 10000,
    
    // 提示词类型选项
    PROMPT_TYPES: [
        { value: 'xl', label: 'XL (YAML关键词匹配)', description: '适用于关键词级别的评测' },
        { value: 'lrb', label: 'LRB (JSON字典解析)', description: '适用于结构化字典输出' }
    ],
    
    // 抽帧模式选项
    SAMPLE_MODES: [
        { value: 'time', label: '按时间间隔', description: '每N秒抽取1帧' },
        { value: 'frame', label: '按帧数间隔', description: '每N帧抽取1帧' }
    ],
    
    // 状态显示配置
    STATUS: {
        completed: { icon: '✅', label: '已完成', color: '#4CAF50' },
        created: { icon: '📝', label: '已创建', color: '#2196F3' },
        inferencing: { icon: '🔄', label: '推理中', color: '#FF9800' },
        processing: { icon: '⚙️', label: '处理中', color: '#9C27B0' },
        running: { icon: '🔄', label: '运行中', color: '#FF9800' },
        stopped: { icon: '⏹️', label: '已停止', color: '#607D8B' },
        failed: { icon: '❌', label: '失败', color: '#F44336' },
        not_found: { icon: '⚠️', label: '未找到', color: '#9E9E9E' }
    },
    
    // 图表颜色
    CHART_COLORS: {
        accuracy: '#4CAF50',
        precision: '#2196F3',
        recall: '#FF9800',
        fpr: '#F44336',
        fnr: '#9C27B0',
        tp: '#4CAF50',
        tn: '#2196F3',
        fp: '#FF9800',
        fn: '#F44336'
    }
};

// 导出配置
if (typeof module !== 'undefined' && module.exports) {
    module.exports = CONFIG;
}
