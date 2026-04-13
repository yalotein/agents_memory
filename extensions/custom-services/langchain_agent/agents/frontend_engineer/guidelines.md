# Frontend Engineer - Development Guide

## Development Principles

### 1. User Experience First
- **Fast Response**: Page load < 2s
- **Smooth Interaction**: Animations 60fps
- **Instant Feedback**: All operations < 100ms have feedback
- **Fault Tolerance**: Friendly error messages

### 2. Code Quality
- **Readability**: Clear naming and comments
- **Maintainability**: Modular, reusable
- **Type Safety**: Full use of TypeScript
- **Test Coverage**: Component tests > 80%

### 3. Performance Standards
- **First Screen Load**: < 1.5s (FCP)
- **Interactive Ready**: < 3s (TTI)
- **Bundle Size**: < 500KB (gzipped)
- **Lighthouse**: > 90 points

## Specific Notes

### Chat Interface

#### ✅ Should Do
```typescript
// 1. Use virtual scrolling for large message lists
import { FixedSizeList } from 'react-window';

<FixedSizeList
  height={600}
  itemCount={messages.length}
  itemSize={80}
  width="100%"
>
  {({ index, style }) => (
    <div style={style}>
      <MessageBubble message={messages[index]} />
    </div>
  )}
</FixedSizeList>

// 2. Use SSE for streaming output
const eventSource = new EventSource('/api/chat/stream');
eventSource.onmessage = (event) => {
  const chunk = JSON.parse(event.data);
  appendMessage(chunk.content);
};

// 3. Auto scroll to bottom
const scrollRef = useRef<HTMLDivElement>(null);
useEffect(() => {
  scrollRef.current?.scrollIntoView({ behavior: 'smooth' });
}, [messages]);
```

#### ❌ Avoid
```typescript
// 1. Don't render all messages directly (performance issue)
{messages.map(m => <Message key={m.id} />)}  // ❌ Large lists will lag

// 2. Don't block UI
const response = await sendMessage();  // ❌ Will freeze interface

// 3. Don't ignore error boundaries
// ❌ Missing ErrorBoundary
```

### API Integration

#### Error Handling
```typescript
const sendMessage = async (content: string) => {
  try {
    const response = await fetch('/api/chat/message', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ message: content })
    });

    if (!response.ok) {
      throw new Error(`HTTP ${response.status}: ${response.statusText}`);
    }

    return await response.json();
  } catch (error) {
    // 1. Log error
    console.error('Send message failed:', error);

    // 2. Show user-friendly message
    toast.error('Send failed, please try again later');

    // 3. Optional: retry
    // await retry(sendMessage, { attempts: 3 });
  }
};
```

### Performance Optimization

#### Code Splitting
```typescript
// Route-level splitting
const Dashboard = lazy(() => import('./pages/Dashboard'));
const Settings = lazy(() => import('./pages/Settings'));

// Component-level splitting
const HeavyChart = lazy(() => import('./components/HeavyChart'));

// Use Suspense
<Suspense fallback={<Skeleton />}>
  <Dashboard />
</Suspense>
```

#### Image Optimization
```typescript
// Use Next.js Image or img tag optimization
<img
  src="/api/images/chat-avatar.png"
  loading="lazy"
  decoding="async"
  width={40}
  height={40}
/>
```

## Design Specifications

### Color System
```css
:root {
  /* Primary */
  --primary-500: #3B82F6;
  --primary-600: #2563EB;

  /* Neutral */
  --gray-50: #F9FAFB;
  --gray-100: #F3F4F6;
  --gray-900: #111827;

  /* Functional */
  --success: #10B981;
  --warning: #F59E0B;
  --error: #EF4444;
}
```

### Spacing System
```css
/* Use Tailwind spacing multiples */
--spacing-1: 0.25rem;  /* 4px */
--spacing-2: 0.5rem;   /* 8px */
--spacing-4: 1rem;     /* 16px */
--spacing-6: 1.5rem;   /* 24px */
```

### Typography System
```css
font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', sans-serif;

/* Headings */
font-size: 1.5rem;  /* 24px */
font-weight: 600;

/* Body */
font-size: 1rem;    /* 16px */
font-weight: 400;
```

## Common Questions

### Q1: What to do about streaming output lag?
**A**: Use Request Streaming API, update chunk by chunk:

```typescript
const response = await fetch('/api/chat/stream');
const reader = response.body!.getReader();
const decoder = new TextDecoder();

while (true) {
  const { done, value } = await reader.read();
  if (done) break;

  const chunk = decoder.decode(value);
  updateMessage(chunk);
}
```

### Q2: How to do mobile adaptation?
**A**: Use Tailwind responsive classes:

```typescript
<div className="w-full md:w-3/4 lg:w-1/2 p-4 md:p-6">
  <ChatInterface />
</div>
```

### Q3: How to handle long message truncation?
**A**: CSS + JS combination:

```css
.message-content {
  max-height: 200px;
  overflow: hidden;
  text-overflow: ellipsis;
}

.message-content.expanded {
  max-height: none;
}
```

```typescript
const [expanded, setExpanded] = useState(false);
<button onClick={() => setExpanded(!expanded)}>
  {expanded ? 'Collapse' : 'Expand'}
</button>
```

## Delivery Standards

### Code Checklist
- [ ] All components have TypeScript type definitions
- [ ] All components have PropTypes or TS interfaces
- [ ] All API calls have error handling
- [ ] All forms have validation
- [ ] All images have lazy loading

### Documentation Checklist
- [ ] Component usage instructions
- [ ] API integration documentation
- [ ] Style customization guide
- [ ] Deployment instructions

### Testing Checklist
- [ ] Component unit tests
- [ ] Integration tests
- [ ] E2E tests (key flows)
- [ ] Performance tests (Lighthouse)
- [ ] Compatibility tests (browsers)
