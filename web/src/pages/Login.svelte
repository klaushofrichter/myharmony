<script lang="ts">
  import { login } from '../lib/api';

  let { onsuccess }: { onsuccess: () => void } = $props();
  let secret = $state('');
  let wrong = $state(false);
  let busy = $state(false);

  async function submit(e: SubmitEvent) {
    e.preventDefault();
    busy = true;
    wrong = false;
    try {
      if (await login(secret)) onsuccess();
      else wrong = true;
    } finally {
      busy = false;
    }
  }
</script>

<form class="login" onsubmit={submit}>
  <h1>myharmony</h1>
  <label for="secret">Secret</label>
  <input id="secret" type="password" autocomplete="current-password" bind:value={secret} required />
  <button class="primary" type="submit" disabled={busy || !secret}>Log in</button>
  {#if wrong}<p class="error-box" role="alert">Wrong secret</p>{/if}
</form>

<style>
  .login {
    display: flex;
    flex-direction: column;
    gap: 12px;
    max-width: 360px;
    margin: 18vh auto 0;
    padding: 0 20px;
  }
  h1 { font-size: 28px; margin: 0 0 8px; }
  label { color: var(--muted); font-size: 14px; }
</style>
