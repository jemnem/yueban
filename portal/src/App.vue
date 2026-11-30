<script setup lang="ts">
import { toast } from './ui'
</script>

<template>
  <header class="topbar">
    <div class="brand">知乎学伴 <em>卷宗</em></div>
    <router-link class="me-btn" to="/me" style="text-decoration: none">我的</router-link>
  </header>
  <router-view v-slot="{ Component }">
    <transition name="fade"><component :is="Component" /></transition>
  </router-view>
  <nav class="tabbar">
    <span class="tabbar-brand">知乎学伴 <em>卷宗</em></span>
    <router-link to="/">卷宗架</router-link>
    <router-link to="/me">我的</router-link>
  </nav>
  <div v-if="toast" class="toast">{{ toast }}</div>
</template>
