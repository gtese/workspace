# ============================================================================
# 集群自助查询快捷命令（2026-12-08 运维添加）
#
#   host-status   查看当前节点资源：内存/Swap 水位、各用户占用、Top 进程、
#                 以及最近被 OOM 杀掉的进程
#   slurm-status  查看 Slurm 集群：分区空闲、节点状态、排队作业与原因、自己的作业
#
# 说明：本文件只定义两个别名，不修改 PATH、不执行任何命令、不访问网络存储，
#       对现有会话和作业没有任何影响；仅对之后新打开的交互式 shell 生效。
# ============================================================================

alias host-status='/eda/workspace/reports/host-status/host-status.sh'
alias slurm-status='/eda/workspace/reports/slurm-status/slurm-status.sh'
