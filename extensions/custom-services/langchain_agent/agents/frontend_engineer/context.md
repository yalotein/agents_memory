# Frontend Engineer - Project Context

## Project Overview

### Objectives
Build a modern, high-performance frontend interface for RAGFlow LangChain Agent, supporting real-time conversation, streaming output, and monitoring features.

### Tech Stack
- **Frontend Framework**: React 18 + TypeScript
- **Build Tool**: Vite
- **Styling**: Tailwind CSS
- **State Management**: Zustand
- **Requests**: fetch + SSE
- **Testing**: Vitest + Testing Library

### Backend API
- **Base URL**: `http://localhost:8000`
- **WebSocket**: `ws://localhost:8000/ws`
- **SSE**: `/api/chat/stream`

## Existing Code Structure

```
langchain_agent/
├── api.py                 # FastAPI backend
├── agent_runner.py        # Agent executor
├── supabase_memory.py     # Supabase storage
└── ragflow_mcp.py         # RAGFlow MCP client
```

## Frontend Features to Implement

### Phase 1: Basic Chat Interface
- [ ] Message list component
- [ ] Input box component
- [ ] Streaming output
- [ ] History message loading

### Phase 2: Advanced Features
- [ ] Query preprocessing UI
- [ ] Response validation indicator
- [ ] Degradation strategy prompts

### Phase 3: Monitoring Dashboard
- [ ] Performance metric cards
- [ ] Real-time charts
- [ ] Cache status

### Phase 4: Long-term Memory Management
- [ ] User profile display
- [ ] Memory timeline
- [ ] Preference settings

## Constraints

### Performance Requirements
- **First Screen Load**: < 1.5s
- **Interaction Response**: < 100ms
- **Bundle Size**: < 500KB (gzipped)

### Compatibility
- **Browsers**: Chrome 90+, Safari 15+, Firefox 88+
- **Mobile**: iOS 14+, Android 10+

### Accessibility
- **WCAG**: 2.1 AA level
- **Keyboard Navigation**: Full feature support
- **Screen Reader**: ARIA labels

## Reference Materials

### Design Specs
- Figma: [Link to be added]
- Design System: [Link to be added]

### API Documentation
- FastAPI Docs: `http://localhost:8000/docs`
- API Spec: [To be improved]

### Technical Documentation
- React Docs: https://react.dev
- Tailwind CSS: https://tailwindcss.com
- Vite Docs: https://vitejs.dev

## Common Commands

### Development
```bash
npm run dev      # Start dev server
npm run build    # Production build
npm run preview  # Preview build result
npm run lint     # ESLint check
npm run test     # Run tests
```

### Build
```bash
npm run build    # Build production version
npm run serve    # Preview build result
```

## Project History

### Completed
- [x] Basic project structure
- [x] Vite + React + TypeScript config
- [x] Tailwind CSS config

### In Progress
- [ ] Chat interface component library
- [ ] API integration layer
- [ ] State management

### To Start
- [ ] Streaming output implementation
- [ ] Monitoring dashboard
- [ ] Performance optimization

## Contacts

- **Backend Integration**: Backend Engineer
- **Testing**: QA Engineer
- **Product**: [TBD]
