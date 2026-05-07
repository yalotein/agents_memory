# agents_memory Deployment Requirements Checklist

> For confirming deployment requirements with management, 2026-04-24

## I. Usage Scenarios

### 1.1 What type of platform is this?

- [ y] **Internal Development Platform** - Team internal API for application development
- [ y] **External SaaS Service** - Direct use by external customers
- [ y] **Hybrid Mode** - Internal + External (seamless, external calls API directly)

### 1.2 Who are the primary users?

- [ y] Developers (API calls)
- [ y] Business Staff (UI users)
- [ n] External Customers
- [ n] Other Systems (automated calls)

---

## II. Access Methods

### 2.1 Network Access Scope

- [ y] Internal network only (http://192.168.x.x)
- [ n] Public access, no domain (http://IP)
- [ n] Public access + domain (https://xxx.com)

### 2.2 Is HTTPS required?

- [ ] **Yes** - Involves user data, payment, sensitive information
- [ y] **No** - Internal/test environment
- [ ] **Not deploying now, add later**

### 2.3 Domain Status

- [ ] Existing domain (fill in: ____________________)
- [ ] Need to purchase domain
- [ ] Using Tailscale domain (cannot configure Let's Encrypt)
- [ y] No domain needed for now

---

## III. Functional Components

### 3.1 Required Components (Core)

- [ y] **LangChain Agent API** - Core Agent service
- [ y] **PostgreSQL + pgvector** - Vector database
- [ y] **Redis** - Cache/Queue
- [ y] **MinIO** - Object storage

### 3.2 Optional Components

- [ y] **RAGFlow Backend + Web** - Knowledge base management UI
- [ y] **Vue Frontend** - User chat interface
- [ y] **Supabase** - User authentication, history, RLS
- [ y] **Monitoring (Prometheus + Grafana)** - System monitoring

### 3.3 Which components to deploy?

```
Please confirm during meeting:
y Core components (Agent API + Database + Storage)
□ Full components (plus RAGFlow management UI)
□ All components (plus frontend + monitoring)
```

---

## IV. Performance & Reliability

### 4.1 Expected Concurrency

- [ ] Low concurrency (< 10 simultaneous users)
- [ y] Medium concurrency (10-100)
- [ ] High concurrency (100+)

### 4.2 Is High Availability Required?

- [ ] **Yes** - Multi-server deployment
- [ ] **No** - Single machine is fine, manual recovery when down
- [ y] **Consider later** - Single machine first, scale later

### 4.3 Data Backup Strategy

- [ ] Daily automatic backup
- [ y] Weekly backup
- [ ] Not needed for now
- [ ] Other (__________________)

---

## V. Security

### 5.1 Authentication Method

- [ y] **API Key** - Simple key authentication
- [ ] **JWT Token** - Supabase user authentication
- [ ] **No Authentication** - Internal network open
- [ ] Other (__________________)

### 5.2 Sensitive Operations

- [ y] Allow Agent to call delete/modify tools
- [ ] Read-only operations only

---

## VI. LLM Configuration

### 6.1 LLM Provider

- [ ] Anthropic (messages)
- [ ] OpenAI (chat/completions, responses)

### 6.2 Who Provides API Key?

- [ ] Company already has
- [ ] Need to apply
- [ y] Using test key for now

---

## VII. Timeline Requirements

### 7.1 Deployment Time

- [ y] Deploy ASAP
- [ ] Within this week
- [ ] Within this month
- [ ] No time limit

### 7.2 Phased Deployment?

- [ y] **Yes** - Core features first, add others later
- [ ] **No** - Deploy complete functionality at once

---

## VIII. Cost Considerations

### 8.1 LLM Costs

- [ ] Budget already allocated
- [ ] Need evaluation before applying
- [ ] Company covers for now

### 8.2 Server Resources

- [ y] Existing server (256 cores / 440GB RAM) sufficient
- [ ] Need separate server
- [ ] Need cloud services

---

## IX. Maintenance & Monitoring

### 9.1 Log Management

- [ ] Need centralized log collection
- [ ] Local viewing is fine
- [ y] Not needed for now

### 9.2 Monitoring Alerts

- [ ] Need email/DingTalk/Enterprise WeChat alerts
- [ ] Not needed
- [ y] Add later

---

## X. Other Requirements

- [ ] _________________________________
- [ ] _________________________________
- [ ] _________________________________

---

## Quick Decision Summary (For Management)

If management time is limited, at least confirm these 3 points:

| Must Confirm | Options |
|-------------|---------|
| **1. Who will use it?** | Internal developers / External customers |
| **2. Which components are needed?** | Agent API only / Full platform |
| **3. Is HTTPS/domain needed?** | Yes / No / Not sure yet |

---

> Document location: `/home/xiaozhou/Projects/agents_memory/docs/plans/DEPLOYMENT_CHECKLIST.md`
> Last updated: 2026-04-24
