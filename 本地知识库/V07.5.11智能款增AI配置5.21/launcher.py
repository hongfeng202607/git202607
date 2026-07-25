"""
智行知识库 - 黑窗启动器
用独立的CMD黑窗运行Flask服务，关闭黑窗自动清理所有相关进程。
"""
import subprocess
import os
import sys
import time
import re

def find_pids_on_port(port):
    """查找占用指定端口的进程PID"""
    pids = set()
    try:
        output = subprocess.check_output(
            f'netstat -ano | findstr ":{port}" | findstr "LISTENING"',
            shell=True, text=True, stderr=subprocess.DEVNULL
        )
        for line in output.strip().splitlines():
            m = re.search(r'(\d+)\s*$', line.strip())
            if m:
                pids.add(int(m.group(1)))
    except subprocess.CalledProcessError:
        pass
    return pids


def kill_processes(pids):
    """强制终止多个进程"""
    for pid in pids:
        try:
            subprocess.run(f"taskkill /f /pid {pid}", shell=True,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except Exception:
            pass


def main():
    script_dir = os.path.dirname(os.path.abspath(__file__))
    os.chdir(script_dir)

    port = 8901

    print("=" * 50)
    print("  智行知识库 V07.5.17  (PostgreSQL)")
    print("=" * 50)
    print()

    # 1. 清理旧进程
    print(f"检查端口 {port} 旧进程...")
    old_pids = find_pids_on_port(port)
    if old_pids:
        print(f"发现 {len(old_pids)} 个旧进程，正在清理...")
        kill_processes(old_pids)
        time.sleep(2)
    else:
        print("端口空闲")

    # 2. 启动Flask到独立黑窗
    print(f"启动 Flask 服务...")
    print()
    
    proc = subprocess.Popen(
        [sys.executable, "app.py"],
        creationflags=subprocess.CREATE_NEW_CONSOLE
    )
    
    print(f"  ✅ 服务已启动 (PID: {proc.pid})")
    print(f"  📌 关闭黑窗即可自动停止服务并清理残留进程")
    print(f"  🌐 访问地址: http://localhost:{port}")
    print()
    print("正在等待黑窗关闭...")
    print("-" * 50)
    
    # 3. 等待黑窗关闭（用户关闭黑窗时，app.py进程终止，wait返回）
    proc.wait()
    
    # 4. 黑窗关闭后清理
    print()
    print("黑窗已关闭，正在清理...")
    time.sleep(1)
    
    # 杀死所有可能残留的 python.exe（但保留本 launcher 进程自己）
    current_pid = os.getpid()
    try:
        output = subprocess.check_output(
            'tasklist /fi "imagename eq python.exe" /fo csv /nh',
            shell=True, text=True, stderr=subprocess.DEVNULL
        )
        for line in output.strip().splitlines():
            parts = line.strip('"').split('","')
            if len(parts) >= 2:
                try:
                    pid = int(parts[1])
                    if pid != current_pid:
                        kill_processes({pid})
                except ValueError:
                    pass
    except Exception:
        pass
    
    print("  ✅ 所有相关进程已清理完毕")
    print("  可放心关闭此窗口")
    print()
    input("按 Enter 键退出...")


if __name__ == "__main__":
    main()
