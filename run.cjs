const { spawnSync } = require('child_process');
const { parseArgs } = require("node:util");
const fs = require('fs');
const path = require('path');


const ROOT = path.resolve(__dirname);
const VENV = path.join(ROOT, ".venv");
const REQUIREMENTS = path.join(ROOT, "requirements.txt");
const INSTALLED = path.join(VENV, "installed_req");


function run(command, args = []) {
  const result = spawnSync(command, args, { stdio: 'inherit' });
  return result.status;
}


function ensureVenv() {
  const isWin = process.platform === 'win32';
  if (!fs.existsSync(VENV)) {
    console.log(`Creating virtual environment in '${VENV}'...`);
    run(isWin ? 'python' : 'python3', ['-m', 'venv', VENV]);
  }

  const venvPython = path.join(
    VENV,
    isWin ? 'Scripts' : 'bin',
    isWin ? 'python.exe' : 'python'
  );

  if (fs.existsSync(REQUIREMENTS)) {
    if (!fs.existsSync(INSTALLED) || fs.statSync(REQUIREMENTS).mtimeMs > fs.statSync(INSTALLED).mtimeMs) {
      console.log('Installing/updating requirements...');
      run(venvPython, ['-m', 'pip', 'install', '--upgrade', 'pip']);
      run(venvPython, ['-m', 'pip', 'install', '-r', 'requirements.txt']);
      fs.writeFileSync(INSTALLED, '');
    }
  }

  return venvPython;
}


function main() {
  const python = ensureVenv();
  const { positionals } = parseArgs({
    args: process.argv.slice(2),
    allowPositionals: true,
    strict: false,
  });
  const [script, ...scriptArgs] = positionals;
  if (!script) {
    console.error("Usage: node run.cjs <python script> [script_args...]");
    process.exit(1);
  }

  const cmd = [python, script, ...scriptArgs];
  const [executable, ...args] = cmd;
  process.exit(run(executable, args));
}

main();
