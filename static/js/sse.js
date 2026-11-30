/* 白星 · SSE 解析
   ← 从 index.html 拆出来的一块。POST 不能用 EventSource，只能 fetch + 手解流。

   ★ 这一块**一个 DOM 都不碰**：字节流进 → {name, data} 出。
     所以它最容易单独测，将来换成 WebSocket 也只改这一个文件。
*/
/* ── SSE：POST 不能用 EventSource，只能 fetch + 手解流 ── */
async function* readSSE(response) {
  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  while (true) {
    const { done, value } = await reader.read();
    if (done) break;
    buffer = (buffer + decoder.decode(value, { stream: true })).replace(/\r\n/g, "\n");
    let i;
    while ((i = buffer.indexOf("\n\n")) !== -1) {
      const raw = buffer.slice(0, i);
      buffer = buffer.slice(i + 2);
      const ev = parseSSEBlock(raw);
      if (ev) yield ev;
    }
  }
}
function parseSSEBlock(raw) {
  let name = "message", data = "";
  for (const line of raw.split("\n")) {
    if (line.startsWith(":")) continue;                  // 心跳注释，忽略
    if (line.startsWith("event:")) name = line.slice(6).trim();
    else if (line.startsWith("data:")) data += line.slice(5).trim();
  }
  if (!data) return null;
  try { return { name, data: JSON.parse(data) }; }
  catch { return { name, data: {} }; }
}
export { readSSE, parseSSEBlock };
