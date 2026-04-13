# Knowledge Frontend

**Knowledge Base Management System Frontend Based on RAGFlow**

---

## 📋 Overview

Knowledge Frontend is a modern knowledge base management system based on Vue 3, integrated with the RAGFlow backend API, providing complete knowledge base CRUD operations.

### Key Features

- ✅ **Knowledge Base Management**: Create, edit, delete knowledge bases
- ✅ **Document Management**: Upload, categorize, retrieve documents
- ✅ **Tag System**: Flexible document tagging and categorization
- ✅ **Full-text Search**: Intelligent search based on RAGFlow
- ✅ **Real-time Updates**: Real-time sync with backend

---

## 🚀 Quick Start

### Install Dependencies

```bash
cd extensions/custom-services/knowledge/frontend-vue
npm install
# or
pnpm install
```

### Development Mode

```bash
npm run dev
```

Visit: http://localhost:3001

### Production Build

```bash
npm run build
```

Build output in `dist/` directory

---

## 📁 Project Structure

```
frontend-vue/
├── src/
│   ├── main.ts              # Entry file
│   ├── App.vue              # Root component
│   ├── router/              # Route configuration
│   │   └── index.ts
│   ├── components/          # Vue components
│   │   ├── ChatSidebar.vue
│   │   ├── DocumentViewer.vue
│   │   └── ...
│   ├── views/               # Page views
│   │   ├── DashboardHome.vue
│   │   ├── DirectChat.vue
│   │   ├── DocumentsCenter.vue
│   │   ├── KnowledgeBaseChat.vue
│   │   ├── Login.vue
│   │   ├── MultiChat.vue
│   │   └── SignUp.vue
│   ├── lib/                 # Utility libraries
│   │   └── api/             # API client
│   │       ├── client.ts
│   │       ├── annotations.ts
│   │       ├── chunks.ts
│   │       ├── documents.ts
│   │       ├── knowledgeBases.ts
│   │       ├── ragflowConversation.ts
│   │       └── tags.ts
│   └── env.d.ts             # TypeScript environment definitions
├── index.html               # HTML template
├── vite.config.ts           # Vite configuration
├── tsconfig.json            # TypeScript configuration
├── package.json             # Dependencies configuration
└── pnpm-lock.yaml           # Lock file
```

---

## 🎯 Core Features

### 1. Knowledge Base Management

**Create Knowledge Base:**
```typescript
import { createKnowledgeBase } from '@/lib/api/knowledgeBases';

const kb = await createKnowledgeBase({
  name: 'My Knowledge Base',
  description: 'Description',
  chunkSize: 512,
  chunkOverlap: 50
});
```

**List Knowledge Bases:**
```typescript
import { listKnowledgeBases } from '@/lib/api/knowledgeBases';

const kbs = await listKnowledgeBases();
```

**Delete Knowledge Base:**
```typescript
import { deleteKnowledgeBase } from '@/lib/api/knowledgeBases';

await deleteKnowledgeBase(kbId);
```

### 2. Document Management

**Upload Document:**
```typescript
import { uploadDocument } from '@/lib/api/documents';

const file = event.target.files[0];
await uploadDocument(kbId, file);
```

**List Documents:**
```typescript
import { listDocuments } from '@/lib/api/documents';

const docs = await listDocuments(kbId);
```

**Delete Document:**
```typescript
import { deleteDocument } from '@/lib/api/documents';

await deleteDocument(docId);
```

### 3. Tag Management

**Create Tag:**
```typescript
import { createTag } from '@/lib/api/tags';

const tag = await createTag({
  name: 'AI',
  color: '#FF5733'
});
```

**Assign Tag:**
```typescript
import { assignTag } from '@/lib/api/tags';

await assignTag(docId, tagId);
```

### 4. Search Functionality

**Full-text Search:**
```typescript
import { searchDocuments } from '@/lib/api/documents';

const results = await searchDocuments({
  query: 'machine learning',
  kbId: kbId,
  limit: 10
});
```

---

## 🔌 API Integration

### API Client

```typescript
// src/lib/api/client.ts
const apiClient = axios.create({
  baseURL: import.meta.env.VITE_API_BASE_URL || 'http://localhost:80/api',
  timeout: 30000,
  headers: {
    'Content-Type': 'application/json'
  }
});

// Request interceptor
apiClient.interceptors.request.use((config) => {
  const token = localStorage.getItem('token');
  if (token) {
    config.headers.Authorization = `Bearer ${token}`;
  }
  return config;
});

// Response interceptor
apiClient.interceptors.response.use(
  (response) => response.data,
  (error) => {
    console.error('API Error:', error);
    return Promise.reject(error);
  }
);
```

### API Modules

**Knowledge Base API:**
```typescript
// src/lib/api/knowledgeBases.ts
export const knowledgeBasesApi = {
  list: () => apiClient.get('/knowledge_bases'),
  create: (data) => apiClient.post('/knowledge_bases', data),
  get: (id) => apiClient.get(`/knowledge_bases/${id}`),
  update: (id, data) => apiClient.put(`/knowledge_bases/${id}`, data),
  delete: (id) => apiClient.delete(`/knowledge_bases/${id}`)
};
```

**Document API:**
```typescript
// src/lib/api/documents.ts
export const documentsApi = {
  list: (kbId) => apiClient.get(`/knowledge_bases/${kbId}/documents`),
  upload: (kbId, file) => {
    const formData = new FormData();
    formData.append('file', file);
    return apiClient.post(`/knowledge_bases/${kbId}/documents`, formData, {
      headers: { 'Content-Type': 'multipart/form-data' }
    });
  },
  delete: (id) => apiClient.delete(`/documents/${id}`)
};
```

---

## 🧪 Testing

### Unit Tests

```bash
npm run test
```

### E2E Tests

```bash
npm run test:e2e
```

### Test Coverage

```bash
npm run test:coverage
```

---

## 🔧 Configuration

### Environment Variables

Create a `.env.local` file:

```bash
VITE_API_BASE_URL=http://localhost:80/api
VITE_WS_URL=ws://localhost:80/ws
VITE_APP_TITLE=Knowledge Base
```

### Vite Configuration

```typescript
// vite.config.ts
export default defineConfig({
  plugins: [vue()],
  resolve: {
    alias: {
      '@': fileURLToPath(new URL('./src', import.meta.url))
    }
  },
  server: {
    port: 3001,
    proxy: {
      '/api': {
        target: 'http://localhost:80',
        changeOrigin: true
      }
    }
  }
});
```

---

## 📦 Dependencies

### Core Dependencies

```json
{
  "dependencies": {
    "vue": "^3.4.0",
    "vue-router": "^4.2.0",
    "axios": "^1.6.0",
    "pinia": "^2.1.0"
  }
}
```

### Development Dependencies

```json
{
  "devDependencies": {
    "@vitejs/plugin-vue": "^5.0.0",
    "typescript": "^5.3.0",
    "vite": "^5.0.0",
    "vitest": "^1.0.0"
  }
}
```

---

## 🎨 Styling

**Using CSS Modules:**
```vue
<template>
  <div class="container">
    <h1 class="title">{{ title }}</h1>
  </div>
</template>

<style scoped>
.container {
  padding: 20px;
}

.title {
  color: #333;
  font-size: 24px;
}
</style>
```

**Theme Configuration:**
```typescript
// src/styles/theme.ts
export const theme = {
  colors: {
    primary: '#1890ff',
    success: '#52c41a',
    warning: '#faad14',
    error: '#f5222d'
  },
  fontSize: {
    small: '12px',
    medium: '14px',
    large: '16px'
  }
};
```

---

## 🚢 Deployment

### Docker Deployment

```dockerfile
# Dockerfile
FROM node:18-alpine as build
WORKDIR /app
COPY package*.json ./
RUN npm install
COPY . .
RUN npm run build

FROM nginx:alpine
COPY --from=build /app/dist /usr/share/nginx/html
EXPOSE 80
CMD ["nginx", "-g", "daemon off;"]
```

### Docker Compose

```yaml
version: '3.8'
services:
  knowledge-frontend:
    build: .
    ports:
      - "3001:80"
    environment:
      - VITE_API_BASE_URL=http://ragflow-api:80/api
    depends_on:
      - ragflow-api
```

---

## 🐛 FAQ

### Q: Cannot connect to API in development mode?

**A:** Check Vite proxy configuration and backend service status

```bash
# Check backend service
curl http://localhost:80/api/health

# Check proxy configuration
cat vite.config.ts
```

### Q: Blank page after production build?

**A:** Check base path configuration

```typescript
// vite.config.ts
export default defineConfig({
  base: '/knowledge/', // Set correct base path
});
```

### Q: TypeScript type errors?

**A:** Run type check

```bash
npm run type-check
```

---

## 📚 Related Documentation

- [Vue 3 Documentation](https://vuejs.org/)
- [Vite Documentation](https://vitejs.dev/)
- [RAGFlow API Documentation](https://github.com/infiniflow/ragflow)
- [TypeScript Documentation](https://www.typescriptlang.org/)

---

## 🤝 Contributing

Contributions are welcome! Please read the [Contributing Guide](../../../../docs/CONTRIBUTING.md)

---

## 📞 Support

- **Issues**: [Submit Issues](https://github.com/frankji-groundcontrol/agents_memory/issues)
- **Discussions**: [Join Discussions](https://github.com/frankji-groundcontrol/agents_memory/discussions)

---

**Last Updated**: 2026-04-13
**Maintainer**: agents_memory Team
