/**
 * VLM 评测系统图表渲染
 */
class ChartRenderer {
    constructor() {
        this.charts = {};
    }

    /**
     * 从 metrics 中提取 frame_level 数据（兼容扁平和嵌套格式）
     */
    _extractLevel(metrics, level) {
        if (metrics && metrics[level]) return metrics[level];
        return metrics || {};
    }

    /**
     * 销毁已有图表
     */
    destroyChart(chartId) {
        if (this.charts[chartId]) {
            this.charts[chartId].destroy();
            delete this.charts[chartId];
        }
    }

    /**
     * 渲染指标柱状图
     */
    renderMetricsBar(canvasId, metrics) {
        this.destroyChart(canvasId);
        
        const ctx = document.getElementById(canvasId);
        if (!ctx) return;

        // 优先使用 frame_level，兼容旧扁平结构
        const m = this._extractLevel(metrics, 'frame_level');
        const accuracy = m['准确率(Accuracy)'] || m['准确率'] || 0;
        const precision = m['精确率(Precision)'] || m['精确率'] || 0;
        const recall = m['召回率(Recall)'] || m['召回率'] || 0;
        const fpr = m['误检率(FPR/误报率)'] || m['误检率'] || 0;
        const fnr = m['漏检率(FNR/漏报率)'] || m['漏检率'] || 0;

        this.charts[canvasId] = new Chart(ctx, {
            type: 'bar',
            data: {
                labels: ['准确率', '精确率', '召回率', '误检率', '漏检率'],
                datasets: [{
                    label: '评测指标 (%)',
                    data: [accuracy, precision, recall, fpr, fnr],
                    backgroundColor: [
                        CONFIG.CHART_COLORS.accuracy,
                        CONFIG.CHART_COLORS.precision,
                        CONFIG.CHART_COLORS.recall,
                        CONFIG.CHART_COLORS.fpr,
                        CONFIG.CHART_COLORS.fnr
                    ],
                    borderWidth: 0,
                    borderRadius: 4
                }]
            },
            options: {
                responsive: true,
                maintainAspectRatio: false,
                plugins: {
                    legend: { display: false },
                    tooltip: {
                        callbacks: {
                            label: (ctx) => `${ctx.parsed.y.toFixed(2)}%`
                        }
                    }
                },
                scales: {
                    y: {
                        beginAtZero: true,
                        max: 100,
                        ticks: {
                            callback: (value) => `${value}%`
                        }
                    }
                }
            }
        });
    }

    /**
     * 渲染混淆矩阵饼图
     */
    renderConfusionPie(canvasId, metrics) {
        this.destroyChart(canvasId);
        
        const ctx = document.getElementById(canvasId);
        if (!ctx) return;

        const m = this._extractLevel(metrics, 'frame_level');
        const tp = m.tp || m.TP || 0;
        const tn = m.tn || m.TN || 0;
        const fp = m.fp || m.FP || 0;
        const fn = m.fn || m.FN || 0;

        this.charts[canvasId] = new Chart(ctx, {
            type: 'doughnut',
            data: {
                labels: ['TP (真阳性)', 'TN (真阴性)', 'FP (误检)', 'FN (漏检)'],
                datasets: [{
                    data: [tp, tn, fp, fn],
                    backgroundColor: [
                        CONFIG.CHART_COLORS.tp,
                        CONFIG.CHART_COLORS.tn,
                        CONFIG.CHART_COLORS.fp,
                        CONFIG.CHART_COLORS.fn
                    ],
                    borderWidth: 2,
                    borderColor: '#ffffff'
                }]
            },
            options: {
                responsive: true,
                maintainAspectRatio: false,
                plugins: {
                    legend: {
                        position: 'right',
                        labels: {
                            padding: 15,
                            usePointStyle: true
                        }
                    },
                    tooltip: {
                        callbacks: {
                            label: (ctx) => {
                                const total = ctx.dataset.data.reduce((a, b) => a + b, 0);
                                const percent = total > 0 ? ((ctx.parsed / total) * 100).toFixed(1) : 0;
                                return `${ctx.label}: ${ctx.parsed} (${percent}%)`;
                            }
                        }
                    }
                }
            }
        });
    }

    /**
     * 渲染多任务趋势对比图
     */
    renderTrendLine(canvasId, tasksData) {
        this.destroyChart(canvasId);
        
        const ctx = document.getElementById(canvasId);
        if (!ctx || !tasksData || tasksData.length === 0) return;

        // 提取每个任务的准确率
        const labels = tasksData.map(t => t.task_id.split('_').slice(0, 2).join('_'));
        const accuracyData = tasksData.map(t => {
            const raw = t.metrics || {};
            const m = raw.frame_level || raw;
            return m['准确率(Accuracy)'] || m['准确率'] || 0;
        });
        const precisionData = tasksData.map(t => {
            const raw = t.metrics || {};
            const m = raw.frame_level || raw;
            return m['精确率(Precision)'] || m['精确率'] || 0;
        });
        const recallData = tasksData.map(t => {
            const raw = t.metrics || {};
            const m = raw.frame_level || raw;
            return m['召回率(Recall)'] || m['召回率'] || 0;
        });

        this.charts[canvasId] = new Chart(ctx, {
            type: 'line',
            data: {
                labels: labels,
                datasets: [
                    {
                        label: '准确率',
                        data: accuracyData,
                        borderColor: CONFIG.CHART_COLORS.accuracy,
                        backgroundColor: CONFIG.CHART_COLORS.accuracy + '33',
                        tension: 0.3,
                        fill: false
                    },
                    {
                        label: '精确率',
                        data: precisionData,
                        borderColor: CONFIG.CHART_COLORS.precision,
                        backgroundColor: CONFIG.CHART_COLORS.precision + '33',
                        tension: 0.3,
                        fill: false
                    },
                    {
                        label: '召回率',
                        data: recallData,
                        borderColor: CONFIG.CHART_COLORS.recall,
                        backgroundColor: CONFIG.CHART_COLORS.recall + '33',
                        tension: 0.3,
                        fill: false
                    }
                ]
            },
            options: {
                responsive: true,
                maintainAspectRatio: false,
                plugins: {
                    legend: {
                        position: 'top'
                    }
                },
                scales: {
                    y: {
                        beginAtZero: true,
                        max: 100,
                        ticks: {
                            callback: (value) => `${value}%`
                        }
                    }
                }
            }
        });
    }
}

// 全局图表渲染器实例
const chartRenderer = new ChartRenderer();
