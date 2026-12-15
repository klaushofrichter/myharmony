<script lang="ts">
  let { message, bad = false }: { message: string; bad?: boolean } = $props();
</script>

<div class="toast" class:bad role="status" aria-live="polite">{message}</div>
