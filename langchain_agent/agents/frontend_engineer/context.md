# Frontend Engineer - 项目上下文

## 项目概述

### 目标
为 RAGFlow LangChain Agent 构建现代化、高性能的前端界面，支持实时对话、流式输出和监控功能。

### 技术栈
- **前端框架**: React 18 + TypeScript
- **构建工具**: Vite
- **样式**: Tailwind CSS
- **状态管理**: Zustand
- **请求**: fetch + SSE
- **测试**: Vitest + Testing Library

### 后端 API
- **Base URL**: `http://localhost:8000`
- **WebSocket**: `ws://localhost:8000/ws`
- **SSE**: `/api/chat/stream`

## 现有代码结构

```
langchain_agent/
├── api.py                 # FastAPI 后端
├── agent_runner.py        # Agent 执行器
├── supabase_memory.py     # Supabase 存储
└── ragflow_mcp.py         # RAGFlow MCP 客户端
```

## 需要实现的前端功能

### Phase 1: 基础对话界面
- [ ] 消息列表组件
- [ ] 输入框组件
- [ ] 流式输出
- [ ] 历史消息加载

### Phase 2: 高级功能
- [ ] 查询预处理 UI
- [ ] 响应验证指示器
- [ ] 降级策略提示

### Phase 3: 监控面板
- [ ] 性能指标卡片
- [ ] 实时图表
- [ ] 缓存状态

### Phase 4: 长期记忆管理
- [ ] 用户画像展示
- [ ] 记忆时间线
- [ ] 偏好设置

## 约束条件

### 性能要求
- **首屏加载**: < 1.5s
- **交互响应**: < 100ms
- **包大小**: < 500KB (gzipped)

### 兼容性
- **浏览器**: Chrome 90+, Safari 15+, Firefox 88+
- **移动端**: iOS 14+, Android 10+

### 可访问性
- **WCAG**: 2.1 AA 级别
- **键盘导航**: 全功能支持
- **屏幕阅读器**: ARIA 标签

## 参考资料

### 设计稿
- Figma: [链接待添加]
- 设计系统: [链接待添加]

### API 文档
- FastAPI 文档: `http://localhost:8000/docs`
- API 规范: [待完善]

### 技术文档
- React 文档: https://react.dev
- Tailwind CSS: https://tailwindcss.com
- Vite 文档: https://vitejs.dev

## 常用命令

### 开发
```bash
npm run dev      # 启动开发服务器
npm run build    # 生产构建
npm run preview  # 预览构建结果
npm run lint     # ESLint 检查
npm run test     # 运行测试
```

### 构建
```bash
npm run build    # 构建生产版本
npm run serve    # 预览构建结果
```

## 项目历史

### 已完成
- [x] 基础项目结构
- [x] Vite + React + TypeScript 配置
- [x] Tailwind CSS 配置

### 进行中
- [ ] 对话界面组件库
- [ ] API 集成层
- [ ] 状态管理

### 待开始
- [ ] 流式输出实现
- [ ] 监控面板
- [ ] 性能优化

## 联系人

- **后端对接**: Backend Engineer
- **测试**: QA Engineer
- **产品**: [待定]
