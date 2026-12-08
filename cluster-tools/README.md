# cluster-tools — 用户自助查询工具（部署记录）

## 已部署内容

| 文件 | 部署位置 | 说明 |
|---|---|---|
| `profile.d/zz-cluster-status.sh` | `/etc/profile.d/zz-cluster-status.sh` | bash/sh 别名 |
| `profile.d/zz-cluster-status.csh` | `/etc/profile.d/zz-cluster-status.csh` | tcsh 别名 |

提供的别名：

| 别名 | 指向 |
|---|---|
| `host-status` | `/eda/workspace/reports/host-status/host-status.sh` |
| `slurm-status` | `/eda/workspace/reports/slurm-status/slurm-status.sh` |

## 部署范围（2026-12-08）

131、132、133、150、151、152、153、154、155（共 9 台）

文件 md5 一致：`32a04a889ddc6473d3cde70af10694d3`

## 安全性

- 文件**只定义两个 alias**，不修改 `PATH`、不执行任何命令、不访问网络存储
- 由 `/etc/profile` 加载，**仅对之后新打开的交互式 shell 生效**
- 已登录的会话、正在运行的作业**完全不受影响**（profile 只在 shell 启动时读取一次）
- 已验证：部署前后各节点 `squeue` 作业数完全一致；非交互式 shell 无输出、无报错

## 生效方式

用户**新开一个终端**（或重新登录，或执行 `source /etc/profile`）即可使用。

## 回滚

```bash
for h in 131 132 133 150 151 152 153 154 155; do
  ssh root@$h 'rm -f /etc/profile.d/zz-cluster-status.sh /etc/profile.d/zz-cluster-status.csh'
done
```

或单台：

```bash
rm -f /etc/profile.d/zz-cluster-status.sh /etc/profile.d/zz-cluster-status.csh
```

删除后新开的 shell 不再有别名，已打开的 shell 需退出重进。
