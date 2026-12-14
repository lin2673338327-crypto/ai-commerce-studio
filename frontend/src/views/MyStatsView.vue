<script setup>
import StatPanel from '../components/StatPanel.vue'
</script>

<template>
  <!-- 范围不由前端传用户 ID：后端一律取会话（04 §4 规则 5） -->
  <StatPanel scope="self" />
</template>
