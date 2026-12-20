import {defineConfig} from '@playwright/test';
const python = process.platform === 'win32' ? '.venv/Scripts/python.exe' : '.venv/bin/python';
export default defineConfig({testDir:'./tests',timeout:30000,use:{baseURL:'http://127.0.0.1:8177',headless:true},webServer:{command:python+' -m uvicorn api.main:app --host 127.0.0.1 --port 8177',cwd:'../..',url:'http://127.0.0.1:8177',reuseExistingServer:false,timeout:20000}});
