/* OpS Crypt 1.3 — Frontend */
const api = () => window.pywebview.api;

let wallets = [];
let selectedWalletIndices = new Set();
let treasuryIndex = 0;
let collectDestination = null;
let btcCollectDestination = null;
let progressTimer = null;

function showView(id) {
  document.querySelectorAll('.view').forEach(v => v.classList.remove('active'));
  document.querySelectorAll('.nav button').forEach(b => b.classList.remove('active'));
  document.getElementById(id).classList.add('active');
  document.querySelector(`[data-view="${id}"]`)?.classList.add('active');
}

function maskKey(k) {
  if (!k || k.length < 12) return k || '—';
  return k.slice(0, 8) + '…' + k.slice(-6);
}

function showOpAlert(r) {
  if (!r) return;
  const msg = r.alert || r.error || 'Operacao concluida.';
  if (!r.ok) {
    const parts = [r.error || 'Erro na operacao'];
    if (r.error_detail) parts.push(r.error_detail);
    if (r.error_hint) parts.push('Dica: ' + r.error_hint);
    alert(parts.join('\n\n'));
    return;
  }
  if (r.partial) {
    alert('Concluido com avisos:\n\n' + (r.alert || msg));
    return;
  }
  if (r.alert) alert(r.alert);
}

function showLoader(title) {
  const ov = document.getElementById('load-overlay');
  if (!ov) return;
  ov.classList.remove('hidden');
  document.getElementById('load-title').textContent = title || 'Processando...';
  document.getElementById('load-bar-fill').style.width = '0%';
  document.getElementById('load-percent').textContent = '0%';
  document.getElementById('load-step').textContent = 'Iniciando...';
  document.getElementById('load-detail').textContent = '—';
  document.getElementById('load-logs').textContent = '';
  if (progressTimer) clearInterval(progressTimer);
  progressTimer = setInterval(pollProgress, 250);
}

function hideLoader() {
  if (progressTimer) { clearInterval(progressTimer); progressTimer = null; }
  document.getElementById('load-overlay')?.classList.add('hidden');
}

async function pollProgress() {
  try {
    const r = await api().get_progress();
    const p = r.progress || {};
    document.getElementById('load-bar-fill').style.width = (p.percent || 0) + '%';
    document.getElementById('load-percent').textContent = (p.percent || 0).toFixed(1) + '%';
    document.getElementById('load-step').textContent = p.step || '—';
    document.getElementById('load-detail').textContent = p.detail || '—';
    if (p.logs?.length) {
      document.getElementById('load-logs').textContent = p.logs.slice(-12).join('\n');
    }
    if (!p.active && p.finished_at) {
      setTimeout(hideLoader, 600);
    }
  } catch (_) { /* ignore poll errors */ }
}

async function withLoader(title, fn) {
  showLoader(title);
  try {
    return await fn();
  } finally {
    await pollProgress();
    setTimeout(hideLoader, 800);
  }
}

function updateCollectDest(evm, btc) {
  collectDestination = evm || null;
  btcCollectDestination = btc || null;
  const el = document.getElementById('collect-dest');
  const elBtc = document.getElementById('collect-dest-btc');
  if (el) el.textContent = collectDestination || '—';
  if (elBtc) elBtc.textContent = btcCollectDestination || '—';
}

async function init() {
  const info = await api().info();
  document.getElementById('status-vault').textContent = info.vault_exists ? 'Cofre detectado' : 'Sem cofre';
  document.getElementById('status-count').textContent = info.wallet_count || 0;
  if (info.auto?.running) document.getElementById('auto-status').textContent = 'ATIVO';
  treasuryIndex = info.treasury_index ?? 0;
  if (info.treasury_external) document.getElementById('treasury-external').value = info.treasury_external;
  if (info.treasury_btc_external) document.getElementById('treasury-btc-external').value = info.treasury_btc_external;
  updateCollectDest(info.collect_destination, info.btc_collect_destination);
  if (info.treasury) renderTreasury(info.treasury);
}

function renderTreasury(t) {
  const el = document.getElementById('treasury-keys');
  if (!el || !t) return;
  el.innerHTML = `
    <p><b>Tesouraria #${t.index}</b> (${t.role})</p>
    <p class="muted" style="font-size:0.75rem">ETH/BSC: ${t.ethereum}</p>
    <p class="muted" style="font-size:0.75rem">BTC: ${t.bitcoin}</p>
    <p><label>Chave privada EVM</label><input readonly value="${t.eth_private_key || ''}" onclick="this.select()"></p>
    <p><label>WIF Bitcoin</label><input readonly value="${t.btc_wif || ''}" onclick="this.select()"></p>
  `;
  const idxInput = document.getElementById('treasury-set-index');
  if (idxInput) idxInput.value = t.index;
}

async function genMnemonic() {
  const words = parseInt(document.getElementById('mnemonic-words').value, 10);
  const r = await api().generate_mnemonic(words);
  if (r.ok) document.getElementById('mnemonic-input').value = r.mnemonic;
}

function normalizeMnemonic(text) {
  return text.replace(/\ufeff/g, '').trim().toLowerCase().replace(/[^a-z\s]/g, ' ').replace(/\s+/g, ' ').trim();
}

async function deriveWallets() {
  const mnemonic = normalizeMnemonic(document.getElementById('mnemonic-input').value);
  document.getElementById('mnemonic-input').value = mnemonic;
  const count = parseInt(document.getElementById('wallet-count').value, 10);
  const treasury = parseInt(document.getElementById('treasury-index').value, 10);
  if (!count || count < 1) return alert('Informe quantidade valida de carteiras.');
  if (treasury >= count) return alert('Indice tesouraria deve ser menor que a quantidade.');
  if (count > 5000 && !confirm(`${count} carteiras — derivacao pode demorar. Continuar?`)) return;

  const r = await withLoader('Derivar Carteiras HD', () => api().derive_wallets(mnemonic, count, treasury));
  showOpAlert(r);
  if (!r.ok) return;
  wallets = r.wallets;
  treasuryIndex = treasury;
  selectedWalletIndices.clear();
  renderWalletTable();
  document.getElementById('status-count').textContent = r.count;
  const tr = await api().get_treasury();
  if (tr.ok) renderTreasury(tr.treasury);
  const info = await api().info();
  updateCollectDest(info.collect_destination, info.btc_collect_destination);
}

function renderWalletTable() {
  const tb = document.querySelector('#wallet-table tbody');
  tb.innerHTML = wallets.map(w => `
    <tr>
      <td><input type="checkbox" class="wallet-cb" data-idx="${w.index}" ${selectedWalletIndices.has(w.index) ? 'checked' : ''} onchange="toggleWalletSelect(${w.index}, this.checked)"></td>
      <td>${w.index}</td>
      <td><span class="badge ${w.role === 'tesouraria' ? 'badge-treasury' : ''}">${w.role}</span></td>
      <td style="font-size:0.68rem">${w.ethereum}</td>
      <td style="font-size:0.68rem" title="${w.eth_private_key || ''}">${w.eth_private_key ? maskKey(w.eth_private_key) : '—'}</td>
      <td style="font-size:0.68rem">${w.bitcoin}</td>
      <td style="font-size:0.68rem" title="${w.btc_wif || ''}">${w.btc_wif ? maskKey(w.btc_wif) : '—'}</td>
    </tr>`).join('');
  syncSelectAllCheckbox();
}

function toggleWalletSelect(idx, checked) {
  if (checked) selectedWalletIndices.add(idx);
  else selectedWalletIndices.delete(idx);
  syncSelectAllCheckbox();
}

function syncSelectAllCheckbox() {
  const all = document.getElementById('wallet-select-all');
  if (!all || !wallets.length) return;
  all.checked = selectedWalletIndices.size === wallets.length;
  all.indeterminate = selectedWalletIndices.size > 0 && selectedWalletIndices.size < wallets.length;
}

function toggleSelectAll(checked) {
  selectedWalletIndices.clear();
  if (checked) wallets.forEach(w => selectedWalletIndices.add(w.index));
  renderWalletTable();
}

function selectAllWallets(on) { toggleSelectAll(on); }

function selectOperationalWallets() {
  selectedWalletIndices.clear();
  wallets.filter(w => w.role !== 'tesouraria').forEach(w => selectedWalletIndices.add(w.index));
  renderWalletTable();
}

function getSelectedIndices() {
  return Array.from(selectedWalletIndices).sort((a, b) => a - b);
}

async function saveVault() {
  const pw = document.getElementById('vault-password').value;
  if (!pw || pw.length < 8) return alert('Senha minima 8 caracteres.');
  const r = await api().save_vault(pw);
  showOpAlert(r.ok ? { ok: true, alert: 'Cofre salvo localmente (criptografado).' } : r);
}

async function unlockVault() {
  const pw = document.getElementById('vault-password').value;
  const r = await withLoader('Desbloquear Cofre', () => api().unlock_vault(pw));
  showOpAlert(r);
  if (!r.ok) return;
  wallets = r.wallets;
  selectedWalletIndices.clear();
  renderWalletTable();
  if (r.treasury) renderTreasury(r.treasury);
  document.getElementById('status-count').textContent = wallets.length;
  const info = await api().info();
  updateCollectDest(info.collect_destination, info.btc_collect_destination);
}

async function importKeysJs() {
  const fileInput = document.getElementById('keys-js-file');
  const password = document.getElementById('keys-js-password').value;
  if (!fileInput?.files?.length) return alert('Selecione o arquivo JS.');
  if (!password || password.length < 8) return alert('Informe a senha do pacote JS (min. 8 caracteres).');
  const text = await fileInput.files[0].text();
  const r = await withLoader('Importar JS Criptografado', () => api().import_keys_js(text, password));
  showOpAlert(r);
  if (!r.ok) return;
  wallets = r.wallets;
  treasuryIndex = r.treasury?.index ?? 0;
  selectedWalletIndices.clear();
  renderWalletTable();
  if (r.treasury) renderTreasury(r.treasury);
  document.getElementById('status-count').textContent = r.count;
  updateCollectDest(r.collect_destination, r.btc_collect_destination);
}

async function applyTreasuryIndex() {
  const index = parseInt(document.getElementById('treasury-set-index').value, 10);
  const r = await api().set_treasury_index(index);
  showOpAlert(r);
  if (!r.ok) return;
  treasuryIndex = r.treasury_index;
  wallets = wallets.map(w => ({ ...w, role: w.index === treasuryIndex ? 'tesouraria' : 'operacional' }));
  renderWalletTable();
  renderTreasury(r.treasury);
  const info = await api().info();
  updateCollectDest(info.collect_destination, info.btc_collect_destination);
}

async function applyTreasuryExternal() {
  const address = document.getElementById('treasury-external').value.trim();
  const r = await api().set_treasury_external(address);
  showOpAlert(r.ok ? { ok: true, alert: `Tesouraria EVM: ${r.treasury_external || 'HD'}` } : r);
  if (!r.ok) return;
  updateCollectDest(r.collect_destination, btcCollectDestination);
}

async function applyTreasuryBtcExternal() {
  const address = document.getElementById('treasury-btc-external').value.trim();
  const r = await api().set_treasury_btc_external(address);
  showOpAlert(r.ok ? { ok: true, alert: `Tesouraria BTC: ${r.treasury_btc_external || 'HD'}` } : r);
  if (!r.ok) return;
  btcCollectDestination = r.btc_collect_destination;
  document.getElementById('collect-dest-btc').textContent = btcCollectDestination || '—';
}

async function clearTreasuryExternal() {
  document.getElementById('treasury-external').value = '';
  document.getElementById('treasury-btc-external').value = '';
  await api().set_treasury_external('');
  const r = await api().set_treasury_btc_external('');
  const info = await api().info();
  updateCollectDest(info.collect_destination, info.btc_collect_destination);
  alert('Usando tesouraria HD para recebimento em massa (EVM + BTC).');
}

async function collectSelectedToTreasury(selectAll) {
  const network = document.getElementById('collect-treasury-network').value;
  const mode = document.getElementById('collect-treasury-mode').value;
  const contract = document.getElementById('collect-treasury-contract').value.trim();
  const indices = selectAll ? null : getSelectedIndices();
  if (!selectAll && !indices.length) return alert('Selecione ao menos uma carteira na aba Carteiras.');
  const dest = network === 'bitcoin' ? btcCollectDestination : collectDestination;
  const label = selectAll ? 'TODAS operacionais' : `${indices.length} selecionadas`;
  if (!confirm(`Coletar ${label} para ${dest || 'tesouraria'} na rede ${network}? TX REAL mainnet.`)) return;
  const r = await withLoader('Coletar para Tesouraria', () =>
    api().collect_to_treasury(network, indices, mode, contract, selectAll));
  document.getElementById('treasury-log').textContent = JSON.stringify(r, null, 2);
  showOpAlert(r);
}

async function refreshBalances() {
  const r = await withLoader('Consultar Saldos On-Chain', () => api().get_balances());
  showOpAlert(r);
  if (!r.ok) return;
  const tb = document.querySelector('#balance-table tbody');
  tb.innerHTML = r.balances.map(b => `
    <tr>
      <td>${b.index}</td>
      <td>${b.role}</td>
      <td>${b.ethereum.balance} ETH</td>
      <td>${b.bsc.balance} BNB</td>
      <td>${b.bitcoin.balance} BTC</td>
    </tr>`).join('');
}

async function fundWorkers(net) {
  if (!confirm(`Abastecer via tesouraria na rede ${net}? TX REAL mainnet.`)) return;
  const r = await withLoader(`Abastecer ${net.toUpperCase()}`, () => api().fund_workers(net));
  document.getElementById('treasury-log').textContent = JSON.stringify(r, null, 2);
  showOpAlert(r);
  if (r.ok || r.partial) {
    if (r.treasury_private_key) renderTreasury(wallets.find(w => w.role === 'tesouraria') || wallets[0]);
    refreshBalances();
  }
}

async function distributeTokens() {
  const network = document.getElementById('token-network').value;
  const contract = document.getElementById('token-contract').value.trim();
  const amount = document.getElementById('token-amount').value.trim();
  const maxW = parseInt(document.getElementById('token-max').value, 10) || wallets.length;
  if (!confirm(`Distribuir ${amount} tokens para ate ${maxW} carteiras? TX REAL.`)) return;
  const r = await withLoader('Distribuir Token', () => api().distribute_tokens(network, contract, amount, maxW));
  document.getElementById('treasury-log').textContent = JSON.stringify(r, null, 2);
  showOpAlert(r);
}

async function collectWallets() {
  const network = document.getElementById('collect-network').value;
  const to = document.getElementById('collect-to').value.trim();
  const fromI = parseInt(document.getElementById('collect-from').value, 10);
  const toI = parseInt(document.getElementById('collect-to-idx').value, 10);
  const mode = document.getElementById('collect-mode').value;
  const contract = document.getElementById('collect-contract').value.trim();
  if (!to) return alert('Informe endereco destino.');
  if (!confirm(`Coletar carteiras ${fromI}-${toI} para ${to}? TX REAL.`)) return;
  const r = await withLoader('Coletar Fundos', () => api().collect_wallets(network, to, fromI, toI, mode, contract, null));
  document.getElementById('treasury-log').textContent = JSON.stringify(r, null, 2);
  showOpAlert(r);
}

async function sendManual() {
  const from_index = parseInt(document.getElementById('send-from').value, 10);
  const to = document.getElementById('send-to').value.trim();
  const amount = document.getElementById('send-amount').value.trim();
  const network = document.getElementById('send-network').value;
  if (!to || !amount) return alert('Informe destino e quantidade.');
  if (!confirm(`Confirmar envio REAL on-chain (${network})?`)) return;
  const r = await withLoader('Envio Nativo', () => api().send_native(from_index, to, amount, network));
  document.getElementById('treasury-log').textContent = JSON.stringify(r, null, 2);
  showOpAlert(r);
}

async function saveAutoConfig() {
  const tokenEnabled = document.getElementById('token-auto-enabled').checked;
  const config = {
    interval_sec: parseInt(document.getElementById('auto-interval').value, 10),
    networks: ['ethereum', 'bsc', 'bitcoin'],
    min_native: {
      ethereum: parseFloat(document.getElementById('min-eth').value),
      bsc: parseFloat(document.getElementById('min-bnb').value),
      bitcoin: 0.00001,
    },
    fund_native: {
      ethereum: parseFloat(document.getElementById('fund-eth').value),
      bsc: parseFloat(document.getElementById('fund-bnb').value),
      bitcoin: 0.00002,
    },
    token: {
      enabled: tokenEnabled,
      contract: document.getElementById('token-contract-auto').value.trim(),
      amount_per_wallet: document.getElementById('token-amount-auto').value.trim(),
      network: document.getElementById('token-network-auto').value,
      max_wallets: parseInt(document.getElementById('token-max-auto').value, 10) || 200,
    },
  };
  await api().set_auto_config(config);
  alert('Configuracao salva.');
}

async function startAuto() {
  await saveAutoConfig();
  const r = await api().start_automation();
  document.getElementById('auto-status').textContent = r.ok ? 'ATIVO' : r.error;
}

async function stopAuto() {
  await api().stop_automation();
  document.getElementById('auto-status').textContent = 'PARADO';
}

async function pickExportFolder() {
  const r = await api().pick_folder();
  if (!r.ok) {
    if (r.error_code !== 'CANCELLED') showOpAlert(r);
    return null;
  }
  return r.folder;
}

async function exportWalletsToFolder(secrets) {
  const folder = await pickExportFolder();
  if (!folder) return;
  const pw = secrets ? document.getElementById('vault-password').value : null;
  const r = await withLoader('Exportar para Pasta', () => api().export_wallets_to_folder(folder, secrets, pw || null));
  showOpAlert(r.ok ? { ok: true, alert: `Exportado com sucesso!\n\n${r.path}\n${r.summary_path || ''}\n\n${r.wallet_count} carteiras.` } : r);
}

async function exportKeysJsToFolder() {
  const pw = prompt('Senha para criptografar o pacote JS (min. 8 caracteres):');
  if (!pw || pw.length < 8) return alert('Senha minima 8 caracteres.');
  const folder = await pickExportFolder();
  if (!folder) return;
  const r = await withLoader('Exportar JS', () => api().export_keys_js_to_folder(folder, pw));
  showOpAlert(r.ok ? { ok: true, alert: `JS salvo em:\n${r.path}` } : r);
}

window.addEventListener('pywebviewready', init);