#!/usr/bin/env python3
"""
生成可读的一致性检查报告 - HTML格式
"""
import json
from pathlib import Path
from datetime import datetime

HTML_TEMPLATE = """
<!DOCTYPE html>
<html lang="zh-CN">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>病历内部一致性质控报告</title>
    <style>
        body {{
            font-family: "Microsoft YaHei", "PingFang SC", sans-serif;
            max-width: 1200px;
            margin: 0 auto;
            padding: 20px;
            background-color: #f5f5f5;
        }}
        .header {{
            background: linear-gradient(135deg, #667eea 0%, #764ba2 100%);
            color: white;
            padding: 30px;
            border-radius: 10px;
            margin-bottom: 20px;
        }}
        .summary-grid {{
            display: grid;
            grid-template-columns: repeat(auto-fit, minmax(200px, 1fr));
            gap: 15px;
            margin-bottom: 20px;
        }}
        .summary-card {{
            background: white;
            padding: 20px;
            border-radius: 8px;
            box-shadow: 0 2px 4px rgba(0,0,0,0.1);
        }}
        .summary-card h3 {{
            margin: 0 0 10px 0;
            color: #666;
            font-size: 14px;
        }}
        .summary-card .value {{
            font-size: 32px;
            font-weight: bold;
            color: #333;
        }}
        .severity-high {{ color: #e74c3c; }}
        .severity-medium {{ color: #f39c12; }}
        .severity-low {{ color: #3498db; }}
        .severity-info {{ color: #95a5a6; }}
        
        .section {{
            background: white;
            padding: 20px;
            border-radius: 8px;
            margin-bottom: 20px;
            box-shadow: 0 2px 4px rgba(0,0,0,0.1);
        }}
        .section h2 {{
            margin-top: 0;
            color: #2c3e50;
            border-bottom: 2px solid #3498db;
            padding-bottom: 10px;
        }}
        table {{
            width: 100%;
            border-collapse: collapse;
            margin-top: 15px;
        }}
        th, td {{
            padding: 12px;
            text-align: left;
            border-bottom: 1px solid #ddd;
        }}
        th {{
            background-color: #f8f9fa;
            font-weight: bold;
            color: #555;
        }}
        tr:hover {{
            background-color: #f5f5f5;
        }}
        .case-detail {{
            margin-top: 15px;
            padding: 15px;
            background-color: #f8f9fa;
            border-left: 4px solid #3498db;
            border-radius: 4px;
        }}
        .issue-item {{
            margin: 10px 0;
            padding: 10px;
            background: white;
            border-radius: 4px;
            border-left: 3px solid #ddd;
        }}
        .issue-item.high {{ border-left-color: #e74c3c; }}
        .issue-item.medium {{ border-left-color: #f39c12; }}
        .issue-item.low {{ border-left-color: #3498db; }}
        .issue-item.info {{ border-left-color: #95a5a6; }}
        
        .badge {{
            display: inline-block;
            padding: 3px 8px;
            border-radius: 3px;
            font-size: 12px;
            font-weight: bold;
            margin-right: 5px;
        }}
        .badge-high {{ background-color: #e74c3c; color: white; }}
        .badge-medium {{ background-color: #f39c12; color: white; }}
        .badge-low {{ background-color: #3498db; color: white; }}
        .badge-info {{ background-color: #95a5a6; color: white; }}
        
        .filter-buttons {{
            margin: 15px 0;
        }}
        .filter-btn {{
            padding: 8px 15px;
            margin-right: 10px;
            border: none;
            border-radius: 5px;
            cursor: pointer;
            background-color: #ecf0f1;
            color: #2c3e50;
            font-weight: bold;
        }}
        .filter-btn.active {{
            background-color: #3498db;
            color: white;
        }}
        .hidden {{ display: none; }}
        
        .chart {{
            margin: 20px 0;
        }}
    </style>
</head>
<body>
    <div class="header">
        <h1>病历内部一致性质控报告</h1>
        <p>基于内部逻辑检查，不依赖外部医学知识</p>
        <p>生成时间: {generation_time}</p>
    </div>
    
    <div class="summary-grid">
        <div class="summary-card">
            <h3>检查病历数</h3>
            <div class="value">{total_cases}</div>
        </div>
        <div class="summary-card">
            <h3>发现问题数</h3>
            <div class="value">{total_issues}</div>
        </div>
        <div class="summary-card">
            <h3>高严重度</h3>
            <div class="value severity-high">{high_count}</div>
        </div>
        <div class="summary-card">
            <h3>中等严重度</h3>
            <div class="value severity-medium">{medium_count}</div>
        </div>
        <div class="summary-card">
            <h3>低严重度</h3>
            <div class="value severity-low">{low_count}</div>
        </div>
        <div class="summary-card">
            <h3>提示信息</h3>
            <div class="value severity-info">{info_count}</div>
        </div>
    </div>
    
    <div class="section">
        <h2>问题类型分布</h2>
        <table>
            <thead>
                <tr>
                    <th>问题类型</th>
                    <th>数量</th>
                    <th>占比</th>
                </tr>
            </thead>
            <tbody>
                {type_distribution_rows}
            </tbody>
        </table>
    </div>
    
    <div class="section">
        <h2>各病历问题统计</h2>
        <table>
            <thead>
                <tr>
                    <th>病历ID</th>
                    <th>总问题数</th>
                    <th>高</th>
                    <th>中</th>
                    <th>低</th>
                    <th>提示</th>
                    <th>操作</th>
                </tr>
            </thead>
            <tbody>
                {case_summary_rows}
            </tbody>
        </table>
    </div>
    
    <div class="section">
        <h2>详细问题列表</h2>
        <div class="filter-buttons">
            <button class="filter-btn active" onclick="filterBySeverity('all')">全部</button>
            <button class="filter-btn" onclick="filterBySeverity('high')">高</button>
            <button class="filter-btn" onclick="filterBySeverity('medium')">中</button>
            <button class="filter-btn" onclick="filterBySeverity('low')">低</button>
            <button class="filter-btn" onclick="filterBySeverity('info')">提示</button>
        </div>
        {detailed_issues}
    </div>
    
    <script>
        function filterBySeverity(severity) {{
            const items = document.querySelectorAll('.issue-item');
            const buttons = document.querySelectorAll('.filter-btn');
            
            buttons.forEach(btn => btn.classList.remove('active'));
            event.target.classList.add('active');
            
            items.forEach(item => {{
                if (severity === 'all' || item.classList.contains(severity)) {{
                    item.classList.remove('hidden');
                }} else {{
                    item.classList.add('hidden');
                }}
            }});
        }}
        
        function toggleCase(caseId) {{
            const detail = document.getElementById('detail-' + caseId);
            if (detail.classList.contains('hidden')) {{
                detail.classList.remove('hidden');
            }} else {{
                detail.classList.add('hidden');
            }}
        }}
    </script>
</body>
</html>
"""

def generate_html_report(summary_file: Path, output_file: Path):
    """生成HTML格式的一致性检查报告"""
    summary = json.loads(summary_file.read_text(encoding="utf-8"))
    
    # 排除UNKNOWN病例
    valid_cases = [c for c in summary["case_summaries"] if c["case_id"] != "UNKNOWN"]
    
    # 重新统计（排除UNKNOWN）
    total_issues = sum(c["total_issues"] for c in valid_cases)
    severity_dist = {
        "high": 0,
        "medium": 0,
        "low": 0,
        "info": 0
    }
    for case in valid_cases:
        for sev, count in case["severity_counts"].items():
            severity_dist[sev] += count
    
    # 生成问题类型分布行
    type_rows = []
    for type_name, count in sorted(summary["type_distribution"].items(), key=lambda x: -x[1]):
        percentage = (count / total_issues * 100) if total_issues > 0 else 0
        type_rows.append(f"""
            <tr>
                <td>{type_name}</td>
                <td>{count}</td>
                <td>{percentage:.1f}%</td>
            </tr>
        """)
    
    # 生成病例汇总行
    case_rows = []
    for case in sorted(valid_cases, key=lambda x: -x["total_issues"]):
        sev = case["severity_counts"]
        case_rows.append(f"""
            <tr>
                <td>{case["case_id"]}</td>
                <td><strong>{case["total_issues"]}</strong></td>
                <td class="severity-high">{sev.get("high", 0)}</td>
                <td class="severity-medium">{sev.get("medium", 0)}</td>
                <td class="severity-low">{sev.get("low", 0)}</td>
                <td class="severity-info">{sev.get("info", 0)}</td>
                <td><button class="filter-btn" onclick="toggleCase('{case["case_id"]}')">查看详情</button></td>
            </tr>
        """)
    
    # 生成详细问题列表
    detailed_issues = []
    report_dir = summary_file.parent
    
    for case in sorted(valid_cases, key=lambda x: -x["total_issues"]):
        case_id = case["case_id"]
        case_file = report_dir / f"{case_id}_consistency.json"
        
        if not case_file.exists():
            continue
        
        case_data = json.loads(case_file.read_text(encoding="utf-8"))
        
        # 只显示前20个问题，避免页面过长
        issues_html = []
        for i, issue in enumerate(case_data["issues"][:20], 1):
            severity = issue["severity"]
            badge_class = f"badge-{severity}"
            
            details_html = ""
            if "details" in issue and issue["details"]:
                details_items = []
                for key, value in list(issue["details"].items())[:5]:
                    val_str = str(value)
                    if len(val_str) > 100:
                        val_str = val_str[:100] + "..."
                    details_items.append(f"<strong>{key}:</strong> {val_str}")
                details_html = "<br>".join(details_items)
            
            issues_html.append(f"""
                <div class="issue-item {severity}">
                    <span class="badge {badge_class}">{severity.upper()}</span>
                    <strong>{issue.get("type", issue.get("category", "未分类"))}</strong>
                    <p>{issue.get("description", "")}</p>
                    {f'<div style="font-size: 12px; color: #666; margin-top: 10px;">{details_html}</div>' if details_html else ''}
                </div>
            """)
        
        if len(case_data["issues"]) > 20:
            issues_html.append(f"""
                <div style="text-align: center; color: #999; padding: 10px;">
                    ... 还有 {len(case_data["issues"]) - 20} 个问题未显示，请查看JSON文件获取完整列表
                </div>
            """)
        
        detailed_issues.append(f"""
            <div class="case-detail hidden" id="detail-{case_id}">
                <h3>{case_id} - 共 {case["total_issues"]} 个问题</h3>
                {"".join(issues_html)}
            </div>
        """)
    
    # 填充模板
    html_content = HTML_TEMPLATE.format(
        generation_time=datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        total_cases=len(valid_cases),
        total_issues=total_issues,
        high_count=severity_dist["high"],
        medium_count=severity_dist["medium"],
        low_count=severity_dist["low"],
        info_count=severity_dist["info"],
        type_distribution_rows="".join(type_rows),
        case_summary_rows="".join(case_rows),
        detailed_issues="".join(detailed_issues)
    )
    
    output_file.write_text(html_content, encoding="utf-8")
    print(f"HTML报告已生成: {output_file}")

if __name__ == "__main__":
    summary_file = Path("/home/zhangyuan/mywork/Medical/data/internal_consistency_reports_20261030/consistency_summary.json")
    output_file = Path("/home/zhangyuan/mywork/Medical/data/internal_consistency_reports_20261030/consistency_report.html")
    
    generate_html_report(summary_file, output_file)
