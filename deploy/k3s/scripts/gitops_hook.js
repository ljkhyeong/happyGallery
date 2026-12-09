const net = require('node:net');
const request = JSON.parse(process.env.GITOPS_REQUEST);
const client = net.createConnection('/control/control.sock');
let response = '';
client.setTimeout(3200000, () => client.destroy(new Error('호스트 응답 시간이 초과됐습니다.')));
client.on('connect', () => client.write(JSON.stringify(request) + '\n'));
client.on('data', chunk => { response += chunk; });
client.on('end', () => {
  try {
    const result = JSON.parse(response);
    console.log(result.message);
    process.exitCode = result.ok ? 0 : 1;
  } catch (error) { console.error(error.message); process.exitCode = 1; }
});
client.on('error', error => { console.error(error.message); process.exitCode = 1; });
