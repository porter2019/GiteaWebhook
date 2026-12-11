## 接收Gitea的Push通知，然后执行服务器上的sh脚本，实现自动化部署

## Debian13下部署运行

#### 1、Python3

Debian13已经内置了python3，不需要重复安装

#### 2、安装pip

```
sudo apt install python3-pip

#修改镜像地址：
pip config set global.index-url https://mirrors.aliyun.com/pypi/simple/
```

#### 3、安装虚拟环境

```
sudo apt install python3.13-venv
```

#### 4、将项目复制到服务器上

```
# 这里的目录是 /data/webhook
cd /data/webhook
# 创建虚拟环境
python3 -m venv venv
# 激活
source venv/bin/activate
# 安装依赖
pip install --upgrade pip
pip install -r requirements.txt
```

#### 5、做成systemd服务

```
#项目根目录: /data/webhook
#虚拟环境:   /data/webhook/venv
#脚本路径:   /data/webhook/webhook_server.py
#日志路径:   /data/webhook/webhook_server/logs/flask.log
```

创建服务文件

`sudo nano /etc/systemd/system/mywebhook.service`

```
[Unit]
Description=Gitea Webhook Auto Build Service
After=network.target

[Service]
Type=simple
WorkingDirectory=/data/webhook
ExecStart=/data/webhook/venv/bin/python /data/webhook/webhook_server.py
Restart=always
RestartSec=5
StandardOutput=append:/data/webhook/logs/flask.log
StandardError=append:/data/webhook/logs/flask.log
User=root
Group=root
Environment="PYTHONUNBUFFERED=1"

[Install]
WantedBy=multi-user.target
```

启动

```
sudo systemctl daemon-reload
sudo systemctl enable mywebhook
sudo systemctl start mywebhook

# 以后如果需要重启
sudo systemctl restart mywebhook
```

查看运行状态及日志

```
# 运行状态
sudo systemctl status mywebhook

#日志
journalctl -u mywebhook -f
# 或者直接进入logs目录查看
```

卸载
```
sudo systemctl stop mywebhook
sudo systemctl disable mywebhook
sudo rm /etc/systemd/system/mywebhook.service
sudo systemctl daemon-reload
```