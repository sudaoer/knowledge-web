<script setup lang="ts">
withDefaults(defineProps<{ name: string; size?: number }>(), { size: 20 });
const paths: Record<string, string[]> = {
  book: ['M3 4h6a4 4 0 0 1 4 4v13a5 5 0 0 0-4-2H3z', 'M13 8a4 4 0 0 1 4-4h4v15h-4a5 5 0 0 0-4 2'],
  file: ['M5 3h9l5 5v13H5z', 'M14 3v6h5', 'M8 13h8M8 17h6'],
  search: ['M20 20l-5-5', 'M17 10a7 7 0 1 1-14 0 7 7 0 0 1 14 0'],
  plus: ['M12 5v14M5 12h14'],
  menu: ['M4 5h16v14H4z', 'M10 5v14'],
  close: ['M6 6l12 12M6 18L18 6'],
  chevron: ['M9 5l7 7-7 7'],
  arrow: ['M5 12h14M13 6l6 6-6 6'],
  folder: ['M3 6h7l2 3h9v11H3z'],
  grid: ['M4 4h6v6H4zM14 4h6v6h-6zM4 14h6v6H4zM14 14h6v6h-6z'],
  model: ['M9 3h6v5H9zM3 16h6v5H3zM15 16h6v5h-6zM12 8v4M6 16v-4h12v4'],
  edit: ['M14 5l5 5M4 20l5-1L21 7l-5-5L4 14z'],
  eye: ['M2 12s4-7 10-7 10 7 10 7-4 7-10 7-10-7-10-7', 'M15 12a3 3 0 1 1-6 0 3 3 0 0 1 6 0'],
  check: ['M5 12l4 4L19 6'],
  link: ['M10 14l4-4', 'M7 16l-2 2a3 3 0 0 0 4 4l4-4a3 3 0 0 0 0-4', 'M17 8l2-2a3 3 0 0 0-4-4l-4 4a3 3 0 0 0 0 4'],
  list: ['M8 6h13M8 12h13M8 18h13M3 6h.01M3 12h.01M3 18h.01'],
  quote: ['M5 7h5v7H5c0 3-1 4-2 5M14 7h5v7h-5c0 3-1 4-2 5'],
  clock: ['M21 12a9 9 0 1 1-18 0 9 9 0 0 1 18 0', 'M12 7v6l4 2'],
  external: ['M14 3h7v7M10 14L21 3', 'M10 5H3v16h16v-7'],
  alert: ['M12 3L2 21h20z', 'M12 9v5M12 17h.01'],
  lock: ['M5 11h14v10H5z', 'M8 11V7a4 4 0 0 1 8 0v4M12 15v3'],
  home: ['M3 10l9-7 9 7M5 9v12h14V9M9 21v-8h6v8'],
  palette: ['M12 3a9 9 0 1 0 0 18h1a2 2 0 0 0 1.4-3.4 1.5 1.5 0 0 1 1.1-2.6H18a3 3 0 0 0 3-3 9 9 0 0 0-9-9', 'M7 10h.01M10 7h.01M15 7h.01M17 11h.01'],
};
</script>

<template><svg :width="size" :height="size" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path v-for="(path, index) in paths[name] ?? paths.file" :key="index" :d="path" /></svg></template>
