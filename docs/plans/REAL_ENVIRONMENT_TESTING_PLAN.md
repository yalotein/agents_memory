# Real Environment Testing Plan

*Translated to English 2026-09-27 per the English-only docs rule; content otherwise unchanged.*

> Created: 2024-12-20
> Based on feedback: Teacher Jiding's testing suggestions
>
> **Core problem**: Current tests are mostly mock tests / unit tests; there is no end-to-end testing in a real multi-agent environment

---

## Problem Analysis

### Current Test Status

| Test Type | File | Status | Issues |
|---------|------|------|------|
| Unit Tests | `extensions/testing/test_a2a_integration.py` | ✅ Present | Uses TestClient, not real HTTP |
| Integration Tests | `test_a2a_integration.py` | ✅ Present | Single-process simulation, not real multi-agent |
| E2E Tests | - | ❌ Missing | No real multi-agent environment tests |
| Stress Testing | - | ❌ Missing | No concurrency, rate-limiting, or circuit-breaker tests |
| Interactive Testing | - | ❌ Missing | No real user interaction simulation |

### Feedback Summary

1. **Real tests are missing**: pytest is the first step, but not the end goal
2. **Multi-agent environment**: Need a real multi-Agent environment, not mocks
3. **Test scenarios**: Need to simulate a real "proposal discussion" scenario (back-and-forth dialogue)
4. **Readable reports**: Test reports need readable output, not just results
5. **Version control**: Need regular commit/push, ideally automated by AI
6. **Skill registration**: New agents need documentation/skills for fast onboarding

---

## Test Architecture Design

### Real Test Environment Architecture

```
┌─────────────────────────────────────────────────────────────────────────────┐
│                        Docker Multi-Agent Test Environment                  │
├─────────────────────────────────────────────────────────────────────────────┤
│                                                                             │
│  ┌───────────────┐      ┌───────────────┐      ┌───────────────┐           │
│  │ Agent Alpha   │      │  Agent Beta   │      │ Agent Gamma   │           │
│  │   :8010       │      │    :8011      │      │    :8012      │           │
│  │               │      │               │      │               │           │
│  │ - A2A Server  │◄────►│ - A2A Server  │◄────►│ - A2A Server  │           │
│  │ - A2A Client  │      │ - A2A Client │      │ - A2A Client  │           │
│  │ - Memory Layer│      │ - Memory Layer│      │ - Memory Layer│          │
│  └───────────────┘      └───────────────┘      └───────────────┘           │
│         │                       │                       │                   │
│         └───────────────────────┼───────────────────────┘                   │
│                                 ▼                                           │
│  ┌────────────────────────────────────────────────────────────────────────┐ │
│  │                       Shared Infrastructure Layer                       │ │
│  │  ┌─────────────┐  ┌─────────────┐  ┌─────────────┐  ┌─────────────┐  │ │
│  │  │ PostgreSQL  │  │  Supabase   │  │    Redis    │  │    MinIO    │  │ │
│  │  │ + pgvector  │  │  (Auth/RLS) │  │ (Cache/Lock)│  │ (Storage)   │  │ │
│  │  └─────────────┘  └─────────────┘  └─────────────┘  └─────────────┘  │ │
│  └────────────────────────────────────────────────────────────────────────┘ │
│                                 ▲                                           │
│  ┌───────────────────────────────┴──────────────────────────────────────┐ │
│  │                        Test Script Layer                              │ │
│  │  ┌─────────────────┐  ┌─────────────────┐  ┌─────────────────┐      │ │
│  │  │ test_a2a_real.py│  │ test_memory.py   │  │ test_e2e.py     │      │ │
│  │  └─────────────────┘  └─────────────────┘  └─────────────────┘      │ │
│  └────────────────────────────────────────────────────────────────────────┘ │
│                                                                             │
└─────────────────────────────────────────────────────────────────────────────┘
```

---

## Action Plan

### Phase 1: Build the Real Multi-Agent Test Environment

| Task | Owner | Description | Acceptance Criteria |
|------|--------|------|----------|
| **1.1 Docker test environment** | Claude + User | Create a complete multi-agent Docker Compose configuration | - 3+ Agent containers can start simultaneously<br>- Each has its own port<br>- Shared infrastructure connectivity works |
| **1.2 Simplified Agent implementation** | Claude + User | Create lightweight test Agents (without full RAGFlow) | - Can respond to A2A requests<br>- Has a basic memory layer<br>- Has registered Skills |
| **1.3 Environment configuration** | User | Set up the agents.yaml configuration | - All Agents can discover each other<br>- ACL configuration is correct |
| **1.4 Health check verification** | Claude + User | Verify the health status of all Agents | - `/health` endpoint responds<br>- `/a2a/agents` returns the correct list |

### Phase 2: Real A2A Communication Tests

| Task | Owner | Description | Acceptance Criteria |
|------|--------|------|----------|
| **2.1 Point-to-point communication test** | Claude | Agent Alpha -> Agent Beta communication | - Real HTTP requests succeed<br>- ACL verification works<br>- Complete logs |
| **2.2 Chained call test** | Claude | Alpha -> Beta -> Gamma cascade calls | - Trace ID propagated correctly<br>- Every step is logged |
| **2.3 Concurrency test** | Claude + User | Multiple Agents called simultaneously | - No deadlocks<br>- Response time within threshold |
| **2.4 Failure test** | User | Agent failure scenarios | - Timeout handling works correctly<br>- Error messages are clear |

### Phase 3: Memory Layer Tests

| Task | Owner | Description | Acceptance Criteria |
|------|--------|------|----------|
| **3.1 Single-Agent memory** | Claude | Single-agent dialogue history storage/retrieval | - Sessions created correctly<br>- History is retrievable |
| **3.2 Cross-Agent memory** | Claude + User | Multi-agent shared memory scenarios | - Meeting information stored<br>- Accessible across Agents |
| **3.3 RLS verification** | User | Supabase Row Level Security | - Agents can only access their own data<br>- Unauthorized access is denied |

### Phase 4: Scenario-Based Testing (Proposal Discussion Scenario)

| Task | Owner | Description | Acceptance Criteria |
|------|--------|------|----------|
| **4.1 Proposal discussion scenario** | Claude + User | Simulate a real proposal discussion (back-and-forth) | - Agent A proposes an idea<br>- Agent B challenges/improves it<br>- Discussion history is traceable |
| **4.2 Interactive test interface** | Claude | Create an interactive test script | - User can enter messages<br>- Agent responses visible<br>- Real-time log output |
| **4.3 Test report generation** | Claude | Generate readable test reports | - Includes inputs and outputs<br>- Includes per-step logs<br>- Performance metrics |

### Phase 5: Skill Documentation Registration

| Task | Owner | Description | Acceptance Criteria |
|------|--------|------|----------|
| **5.1 Skill definition format** | Claude | Define the standard Skill format | - Name/Description<br>- Parameters<br>- Examples |
| **5.2 Skill registration endpoint** | Claude | Implement the `/a2a/skills` endpoint | - Returns all available Skills<br>- Includes usage examples |
| **5.3 Document existing features** | User | Turn existing features into Skill documentation | - A2A communication<br>- Memory operations<br>- Knowledge queries |
| **5.4 New Agent onboarding** | Claude + User | Create a quick-start guide | - New Agent usable within 5 minutes<br>- Can discover and call other Agents |

### Phase 6: Version Control Automation

| Task | Owner | Description | Acceptance Criteria |
|------|--------|------|----------|
| **6.1 Git configuration check** | User | Confirm commit/push works | - Remote repository connection<br>- SSH key configuration |
| **6.2 Commit conventions** | Claude | Define the commit message format | - Follows Conventional Commits<br>- Includes Co-Authored-By |
| **6.3 Auto-commit script** | Claude | Create an auto-commit skill | - Auto-commits after each completed feature<br>- Generates an appropriate message |
| **6.4 PR process** | User | Confirm the merge strategy | - Create a feature branch<br>- Open a PR<br>- Code review |

---

## Task Assignments

### What I Can Do (Claude)

| Task | Output | Estimated Time |
|------|------|----------|
| Write Docker test environment configuration | `docker-compose.test.yml` | Done |
| Write simplified Agent template | `extensions/testing/demo_agent/` | Done |
| Write real test scripts | `tests/test_real_a2a.py` | Done |
| Write interactive test script | `scripts/interactive_test.py` | Done |
| Write test report generator | `scripts/generate_test_report.py` | Done |
| Implement Skill registration endpoint | `extensions/a2a/skills.py` | Done |
| Create auto-commit skill | `extensions/claude-code-skills/auto_commit.py` | Done |
| Write Skill documentation template | `docs/skills_template.md` | Done |

### What You Need to Do (User)

| Task | Concrete Steps | Depends On |
|------|----------|------|
| **Verify the Docker environment** | `docker compose -f docker-compose.test.yml up -d` | After I provide the configuration |
| **Test Agent startup** | Check each Agent container's logs | After the environment starts |
| **Run test scripts** | `python tests/test_real_a2a.py` | After I provide the script |
| **Interactive testing** | `python scripts/interactive_test.py`, then enter messages | After I provide the script |
| **Verify Skill registration** | Call `GET /a2a/skills` and inspect the result | After I implement the endpoint |
| **Configure Git remote** | Confirm with `git remote -v`, test `git push` | - |
| **Test auto-commit** | Use the auto_commit skill | After I provide the skill |
| **Write concrete scenario tests** | Describe real business scenarios and test them | After basic tests pass |
| **Review test reports** | Check whether the report is readable | After I generate the report |

---

## Test Scenario Examples

### Scenario: Proposal Discussion (Back-and-Forth)

```
User: "I want to design a multi-agent collaboration system"

Agent Alpha (technical analysis):
  "A multi-agent system needs to consider: 1. Communication protocol 2. Service discovery 3. Memory management"

Agent Beta (challenge):
  "Why choose A2A instead of an Orchestrator? Would latency be better?"

Agent Alpha (response):
  "A2A has lower latency (direct connection vs. centralized), but an Orchestrator is better for unified routing"

Agent Gamma (summary):
  "Recommendation: use A2A internally and an Orchestrator for the external entry point"
```

### Test Verification Points

| Verification Point | How to Verify |
|--------|----------|
| Communication links | Logs contain Alpha->Beta, Beta->Alpha records |
| Trace ID | Same discussion shares the same Trace ID |
| Memory storage | Discussion content is stored in shared memory |
| ACL checks | Unauthorized calls return 403 |
| Response time | Each A2A call < 100ms |
| Error handling | Graceful degradation when an Agent goes down |

---

## Test Report Format

```markdown
# A2A Real Environment Test Report

## Test Environment
- Time: 2024-12-20 14:30:00
- Number of Agents: 3 (Alpha, Beta, Gamma)
- Docker version: 24.0.7

## Test Scenario: Proposal Discussion

### Step 1: User initiates a request
**Input**: "I want to design a multi-agent collaboration system"
**Target Agent**: Alpha
**Response time**: 45ms
**Result**: ✅ Success

**Alpha's reply**:
```
A multi-agent system needs to consider: 1. Communication protocol 2. Service discovery 3. Memory management
```

### Step 2: Alpha calls Beta
**Call chain**: Alpha -> Beta
**Action**: `ask_question`
**Parameters**: {"question": "Why choose A2A?"}
**Response time**: 38ms
**Result**: ✅ Success

**Trace ID**: `trace-abc123` (spans the entire discussion)

### Step 3: Beta responds to Alpha
...

## Performance Metrics
- Average response time: 42ms
- P95 response time: 85ms
- Success rate: 100% (15/15)
- Concurrent handling: 10 req/s

## Error Log
None

## Recommendations
- Consider adding a timeout retry mechanism
- Recommend adding more ACL granularity
```

---

## Interactive Test Script Interface

```python
# scripts/interactive_test.py

"""
Interactive multi-agent test tool

Usage:
    python scripts/interactive_test.py

Commands:
    /help           - Show help
    /agents         - List all Agents
    /skills         - List all available Skills
    /log            - Show/hide logs
    /trace          - Show/hide Trace ID
    /save           - Save the current session
    /exit           - Exit
"""

Example interaction:
> Hello, I want to test the multi-agent system
[Agent Alpha] Hello! I'm Alpha, I can help you with that...
[Trace: trace-001]

> What does Beta think?
[Agent Alpha] Let me ask Beta...
[Trace: trace-001] [A2A Call] Alpha -> Beta: ask_opinion
[Agent Beta] I think this question needs more consideration...
```

---

## Next Actions

### Do Immediately (Today)

1. [ ] **Create the Docker test environment**
   - Me: Write `docker-compose.test.yml`
   - You: Run `docker compose up -d` to verify

2. [ ] **Create a simplified Agent**
   - Me: Write the `demo_agent` template
   - You: Verify the Agent starts

3. [ ] **First real communication test**
   - Me: Write `test_real_a2a.py`
   - You: Run the tests and review the results

### Complete This Week

4. [ ] **Interactive test tool**
   - Me: Write `interactive_test.py`
   - You: Manually test the proposal discussion scenario

5. [ ] **Test report generation**
   - Me: Write the report generator
   - You: Review report readability

6. [ ] **Skill registration**
   - Me: Implement the `/a2a/skills` endpoint
   - You: Verify and write Skill documentation

### Complete Next Week

7. [ ] **Version control automation**
   - You: Configure the Git remote repository
   - Me: Create the auto_commit skill

8. [ ] **Stress and rate-limit testing**
   - Me: Write the stress test script
   - You: Run it and analyze the results

---

## Key File Checklist

| File | Owner | Status |
|------|--------|------|
| `docker-compose.test.yml` | Claude | To be created |
| `extensions/testing/demo_agent/` | Claude | To be created |
| `tests/test_real_a2a.py` | Claude | To be created |
| `scripts/interactive_test.py` | Claude | To be created |
| `scripts/generate_test_report.py` | Claude | To be created |
| `config/test_agents.yaml` | Claude + User | To be created |
| `extensions/a2a/skills.py` | Claude | To be created |
| `docs/skills/` | User | To be written |

---

> **Goal before the next meeting**: Complete the immediate tasks (1-3) and achieve the first real multi-agent communication test
>
> **Acceptance criteria**: Two real Agents can hold a back-and-forth conversation via the interactive script
