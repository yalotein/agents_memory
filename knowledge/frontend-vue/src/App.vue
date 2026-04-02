<template>
  <div class="app-shell">
    <header class="topbar">
      <div class="brand">RAGFlow (Vue)</div>
      <div class="hint">迁移中：Vue 前端与 Next 前端可并行运行</div>
    </header>
    <main class="main">
      <RouterView />
    </main>
  </div>
</template>

<script setup lang="ts"></script>

<style>
.app-shell {
  height: 100vh;
  display: flex;
  flex-direction: column;
  font-family: ui-sans-serif, system-ui, -apple-system, Segoe UI, Roboto, Helvetica, Arial, "Apple Color Emoji",
    "Segoe UI Emoji";
}
.topbar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 12px 16px;
  border-bottom: 1px solid #e5e7eb;
}
.brand {
  font-weight: 700;
}
.hint {
  font-size: 12px;
  color: #6b7280;
}
.main {
  flex: 1;
  min-height: 0;
}
</style>







