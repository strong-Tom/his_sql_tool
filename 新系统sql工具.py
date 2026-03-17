import sys
import os
import re
import time
import cx_Oracle
import pandas as pd
import ctypes

ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("HISSQLTool")
from PySide6.QtWidgets import (
    QApplication, QMainWindow, QWidget, QTextEdit,
    QPushButton, QVBoxLayout, QHBoxLayout,
    QTableWidget, QTableWidgetItem,
    QFileDialog, QMessageBox, QTreeWidget, QTreeWidgetItem, QSplitter, QDialog, QProgressBar, QLabel, QHeaderView, QLineEdit
)
from PySide6.QtCore import Qt, QThread, Signal
from PySide6.QtGui import QTextCharFormat, QSyntaxHighlighter, QColor, QFont
from PySide6.QtWidgets import QTableWidget, QTableWidgetItem
from field_map import CUSTOM_MAP  # <-- 自定义映射
from 右侧数据字典 import DataDictWidget
from PySide6.QtGui import QIcon


PAGE_SIZE = 100
SQL_FOLDER = r"C:\Users\Administrator\Desktop\oracle_sql"  # 默认文件夹
username = 'iih'
password = '1WhQjdl43b'
dsn = '172.100.12.10:1521/iih'

# ================= SQL 高亮 =================
class SQLHighlighter(QSyntaxHighlighter):
    KEYWORDS = [
        'SELECT', 'FROM', 'WHERE', 'AND', 'OR', 'INSERT', 'INTO', 'VALUES', 'UPDATE',
        'SET', 'DELETE', 'CREATE', 'TABLE', 'PRIMARY', 'KEY', 'NOT', 'NULL',
        'JOIN', 'LEFT', 'RIGHT', 'INNER', 'OUTER', 'ON', 'ORDER', 'BY', 'GROUP', 'AS',
        'DISTINCT', 'IN', 'LIKE', 'BETWEEN', 'EXISTS', 'CASE', 'WHEN', 'THEN', 'ELSE', 'END'
    ]

    def __init__(self, parent=None):
        super().__init__(parent)
        self.keyword_format = QTextCharFormat()
        self.keyword_format.setForeground(QColor("blue"))
        self.keyword_format.setFontWeight(QFont.Bold)

        self.comment_format = QTextCharFormat()
        self.comment_format.setForeground(QColor("red"))
        self.comment_format.setFontItalic(True)

        self.string_format = QTextCharFormat()
        self.string_format.setForeground(QColor("darkGreen"))



    def highlightBlock(self, text):
        comment_pattern = re.compile(r'--[^\n]*')
        for match in comment_pattern.finditer(text):
            start, end = match.span()
            self.setFormat(start, end - start, self.comment_format)

        string_pattern = re.compile(r"'[^']*'")
        for match in string_pattern.finditer(text):
            start, end = match.span()
            self.setFormat(start, end - start, self.string_format)

        for word in self.KEYWORDS:
            for match in re.finditer(r'\b' + word + r'\b', text, re.IGNORECASE):
                start, end = match.span()
                self.setFormat(start, end - start, self.keyword_format)

# ================= SQL 执行线程 =================
class QueryThread(QThread):
    header_signal = Signal(list)  # 发表头
    row_signal = Signal(list)     # 发数据行
    finished_signal = Signal()
    error_signal = Signal(str)

    def __init__(self, conn, sql, batch_size=PAGE_SIZE):
        super().__init__()
        self.conn = conn
        self.sql = sql
        self.batch_size = batch_size
        self._stop = False

    def run(self):
        try:
            cursor = self.conn.cursor()
            cursor.execute(self.sql)
            columns = [c[0] for c in cursor.description]
            self.header_signal.emit(columns)  # 只发一次表头

            while not self._stop:
                rows = cursor.fetchmany(self.batch_size)
                if not rows:
                    break
                for row in rows:
                    if self._stop:
                        break
                    self.row_signal.emit(list(row))
                    time.sleep(0.01)
            self.finished_signal.emit()
        except Exception as e:
            self.error_signal.emit(str(e))

    def stop(self):
        self._stop = True
        try:
            self.conn.cursor().cancel()
        except:
            pass




# ================= 主程序 =================
class HISSQLTool(QMainWindow):

    def __init__(self):
        super().__init__()
        self.conn = None
        self.current_cursor = None
        self.offset = 0
        self.current_sql = ""
        self.comment_cache = {}
        self.current_file_path = None
        self.query_thread = None
        self.all_sql_items = []  # 缓存所有 SQL 文件项
        self.init_ui()
        self.connect_db()
        self.load_sql_tree()
        # 初始化完成后加载数据字典
        # self.load_data_dict()
        self.setWindowIcon(QIcon("favicon.ico"))

    # ================= UI =================
    def init_ui(self):
        self.setWindowTitle("HIS SQL工具")
        self.resize(1600, 1000)
        main_splitter = QSplitter(Qt.Horizontal)



        # ---------- SQL 文件管理 ----------
        left_widget = QWidget()
        left_layout = QVBoxLayout()

        # 搜索框
        self.search_edit = QLineEdit()
        self.search_edit.setPlaceholderText("搜索 SQL 文件...")
        self.search_edit.textChanged.connect(self.search_sql_tree)
        left_layout.addWidget(self.search_edit)

        self.sql_tree = QTreeWidget()
        self.sql_tree.setHeaderHidden(True)
        self.sql_tree.itemClicked.connect(self.on_tree_item_clicked)
        left_layout.addWidget(self.sql_tree)

        file_btn_layout = QHBoxLayout()
        self.add_file_btn = QPushButton("新增")
        self.delete_file_btn = QPushButton("删除")
        for btn in [self.add_file_btn, self.delete_file_btn]:
            file_btn_layout.addWidget(btn)
        left_layout.addLayout(file_btn_layout)
        left_widget.setLayout(left_layout)
        main_splitter.addWidget(left_widget)

        self.add_file_btn.clicked.connect(self.add_sql_file)
        self.delete_file_btn.clicked.connect(self.delete_sql_file)

        # ---------- SQL 编辑与查询 ----------
        middle_widget = QWidget()
        middle_layout = QVBoxLayout()
        self.sql_edit = QTextEdit()
        self.sql_highlighter = SQLHighlighter(self.sql_edit.document())
        self.sql_edit.textChanged.connect(self.auto_save_file)

        btn_layout = QHBoxLayout()
        self.query_btn = QPushButton("执行SQL")
        self.stop_btn = QPushButton("停止SQL")
        self.commit_btn = QPushButton("提交")
        self.rollback_btn = QPushButton("回滚")
        self.next_btn = QPushButton("下一页")
        self.show_all_btn = QPushButton("显示全部数据")
        self.export_btn = QPushButton("导出Excel")
        self.export_all_btn = QPushButton("导出全部Excel")
        self.desc_btn = QPushButton("查看表结构")
        for btn in [self.query_btn, self.stop_btn, self.next_btn, self.show_all_btn, self.export_btn, self.export_all_btn,  self.desc_btn]:
            btn_layout.addWidget(btn)

        self.table = QTableWidget()
        # self.table = RightClickTable()
        self.table.setAlternatingRowColors(True)
        self.table.setSelectionBehavior(QTableWidget.SelectRows)

        middle_layout.addWidget(self.sql_edit)
        middle_widget.setLayout(middle_layout)
        main_splitter.addWidget(middle_widget)
        middle_layout.addLayout(btn_layout)
        middle_layout.addWidget(self.table)

        # ---------- 提交回滚按钮 ----------
        middle_layout.addWidget(self.commit_btn)
        middle_layout.addWidget(self.rollback_btn)

        # 绑定点击事件
        self.commit_btn.clicked.connect(self.commit_sql)
        self.rollback_btn.clicked.connect(self.rollback_sql)



        main_splitter.setStretchFactor(0, 2)
        main_splitter.setStretchFactor(1, 5)
        main_splitter.setStretchFactor(2, 2)

        container = QWidget()
        layout = QVBoxLayout()
        layout.addWidget(main_splitter)
        container.setLayout(layout)
        self.setCentralWidget(container)

        # ---------- 状态栏 ----------
        self.status_file_label = QLabel("当前文件: None")
        self.status_progress = QProgressBar()
        self.status_progress.setMaximum(0)
        self.status_progress.setVisible(False)
        self.statusBar().addWidget(self.status_file_label)
        self.statusBar().addWidget(self.status_progress)

        # ---------- 功能绑定 ----------
        self.query_btn.clicked.connect(self.run_query)
        self.next_btn.clicked.connect(self.next_page)
        self.stop_btn.clicked.connect(self.stop_query)
        self.export_btn.clicked.connect(self.export_excel)
        self.export_all_btn.clicked.connect(self.export_all_excel)
        self.desc_btn.clicked.connect(self.show_desc)
        self.show_all_btn.clicked.connect(self.show_all_data)


        # HISSQLTool init_ui() 中 main_splitter 已创建
        self.data_dict = DataDictWidget()
        main_splitter.addWidget(self.data_dict)
        self.data_dict.insert_sql.connect(self.insert_sql)
        self.data_dict.insert_where.connect(self.insert_where)

        # 数据库连接成功后
        self.connect_db()
        if self.conn:
            self.data_dict.set_conn(self.conn)



    def commit_sql(self):
        try:
            self.conn.commit()
            QMessageBox.information(self, "提示", "事务已提交")

        except Exception as e:
        # 安全转换异常信息
            try:
                msg = str(e)
            except:
                # 如果 str(e) 出错，就用 repr
                msg = repr(e)

        # 如果是 bytes，就 decode
        if isinstance(msg, bytes):
            msg = msg.decode('utf-8', errors='ignore')

        self.show_error(msg)

    def rollback_sql(self):
        try:
            self.conn.rollback()
            QMessageBox.information(self, "提示", "事务已回滚")
        except Exception as e:
        # 安全转换异常信息
            try:
                msg = str(e)
            except:
                # 如果 str(e) 出错，就用 repr
                msg = repr(e)

    # ================= SQL 文件管理 =================
    def load_sql_tree(self):
        self.sql_tree.clear()
        self.all_sql_items = []
        if not os.path.exists(SQL_FOLDER):
            os.makedirs(SQL_FOLDER)
        self.add_folder_to_tree(SQL_FOLDER, self.sql_tree)

    def add_folder_to_tree(self, folder_path, parent_item):
        for entry in sorted(os.listdir(folder_path)):
            full_path = os.path.join(folder_path, entry)
            if os.path.isdir(full_path):
                folder_item = QTreeWidgetItem(parent_item, [entry])
                folder_item.setData(0, Qt.UserRole, full_path)
                folder_item.setChildIndicatorPolicy(QTreeWidgetItem.ShowIndicator)
                self.add_folder_to_tree(full_path, folder_item)
            elif entry.lower().endswith(".sql"):
                file_item = QTreeWidgetItem(parent_item, [entry])
                file_item.setData(0, Qt.UserRole, full_path)
                self.all_sql_items.append(file_item)

    def search_sql_tree(self, text):
        text = text.lower()
        self.sql_tree.collapseAll()
        for item in self.all_sql_items:
            item.setHidden(text not in item.text(0).lower())
            # 展开父节点
            parent = item.parent()
            while parent:
                parent.setHidden(False)
                parent.setExpanded(True)
                parent = parent.parent()

    def on_tree_item_clicked(self, item, column):
        path = item.data(0, Qt.UserRole)
        if path and os.path.isfile(path):
            self.current_file_path = path
            self.status_file_label.setText(f"当前文件: {os.path.basename(path)}")
            try:
                with open(path, "r", encoding="gbk") as f:
                    content = f.read()
                self.sql_edit.blockSignals(True)
                self.sql_edit.setText(content)
                self.sql_edit.blockSignals(False)
            except Exception as e:
            # 安全转换异常信息
                try:
                    msg = str(e)
                except:
                    # 如果 str(e) 出错，就用 repr
                    msg = repr(e)
    def add_sql_file(self):
        file, _ = QFileDialog.getSaveFileName(self, "新建SQL文件", SQL_FOLDER, "SQL Files (*.sql)")
        if file:
            try:
                os.makedirs(os.path.dirname(file), exist_ok=True)
                with open(file, "w", encoding="gbk") as f:
                    f.write("")
                self.load_sql_tree()
                self.select_tree_item(file)
            except Exception as e:
            # 安全转换异常信息
                try:
                    msg = str(e)
                except:
                    # 如果 str(e) 出错，就用 repr
                    msg = repr(e)

    def delete_sql_file(self):
        item = self.sql_tree.currentItem()
        if not item:
            return
        file_path = item.data(0, Qt.UserRole)
        if not file_path or not os.path.isfile(file_path):
            return
        reply = QMessageBox.question(self, '确认', f"确定删除 {item.text(0)}？", QMessageBox.Yes | QMessageBox.No)
        if reply == QMessageBox.Yes:
            try:
                os.remove(file_path)
                self.load_sql_tree()
                self.sql_edit.clear()
                self.current_file_path = None
                self.status_file_label.setText("当前文件: None")
            except Exception as e:
            # 安全转换异常信息
                try:
                    msg = str(e)
                except:
                    # 如果 str(e) 出错，就用 repr
                    msg = repr(e)

    def auto_save_file(self):
        if self.current_file_path:
            try:
                with open(self.current_file_path, "w", encoding="gbk") as f:
                    f.write(self.sql_edit.toPlainText())
            except Exception as e:
            # 安全转换异常信息
                try:
                    msg = str(e)
                except:
                    # 如果 str(e) 出错，就用 repr
                    msg = repr(e)

    def select_tree_item(self, file_path):
        def traverse(item):
            for i in range(item.childCount()):
                child = item.child(i)
                if child.data(0, Qt.UserRole) == file_path:
                    self.sql_tree.setCurrentItem(child)
                    self.on_tree_item_clicked(child, 0)
                    return True
                if traverse(child):
                    return True
            return False
        for i in range(self.sql_tree.topLevelItemCount()):
            if traverse(self.sql_tree.topLevelItem(i)):
                break

    # ================= 数据库 =================
    def connect_db(self):
        try:
            self.conn = cx_Oracle.connect(username, password, dsn)
        except Exception as e:
        # 安全转换异常信息
            try:
                msg = str(e)
            except:
                # 如果 str(e) 出错，就用 repr
                msg = repr(e)

    # ================= SQL解析 =================
    def get_sql_to_execute(self):
        cursor = self.sql_edit.textCursor()
        selected_text = cursor.selectedText()
        sql_to_run = selected_text if selected_text.strip() else self.sql_edit.toPlainText()
        sql_to_run = sql_to_run.strip()  # 去掉首尾空格
        sql_to_run = re.sub(r';\s*$', '', sql_to_run)  # 去掉末尾分号
        sql_to_run = sql_to_run.replace('\u2029', ' ').replace('\u2028', ' ')  # 替换特殊换行符
        return sql_to_run

    # ================= SQL执行 =================
    def run_query(self):
        self.offset = 0
        self.current_sql = self.get_sql_to_execute()
        if not self.current_sql.strip():
            return
        sql_upper = self.current_sql.strip().upper()
        if sql_upper.startswith("SELECT"):
            # 清空表格，加载第一页
            self.table.clear()
            self.show_status(True)
            try:
                self.load_page(False)  # False 表示不追加，覆盖当前表格
            finally:
                self.show_status(False)
        else:
            self.run_non_select_sql()



    def run_non_select_sql(self):
        sql = self.get_sql_to_execute()
        if not sql.strip():
            return

        cursor = self.conn.cursor()
        try:
            affected = cursor.execute(sql)
            QMessageBox.information(
                self,
                "提示",
                f"执行成功（{cursor.rowcount} 行受影响，未提交）\n请点击提交完成事务"
            )
        except Exception as e:
        # 安全转换异常信息
            try:
                msg = str(e)
            except:
                # 如果 str(e) 出错，就用 repr
                msg = repr(e)


    def next_page(self):
        self.offset += PAGE_SIZE
        self.show_status(True)
        try:
            self.load_page(True)
        finally:
            self.show_status(False)

    def show_all_data(self):
        self.offset = 0
        self.current_sql = self.get_sql_to_execute()
        if not self.current_sql:
            return

        self.table.clear()
        self.show_status(True)

        if self.query_thread and self.query_thread.isRunning():
            self.query_thread.stop()
            self.query_thread.wait()

        self.query_thread = QueryThread(self.conn, self.current_sql, batch_size=PAGE_SIZE)
        self.query_thread.header_signal.connect(self.setup_table_header)
        self.query_thread.row_signal.connect(self.append_row)
        self.query_thread.finished_signal.connect(self.query_finished)
        self.query_thread.error_signal.connect(self.show_error)
        self.query_thread.start()

    def setup_table_header(self, columns):
        self.table.setColumnCount(len(columns))
        table_name = self.detect_table()
        comment_map = self.get_table_comments(table_name) if table_name else {}
        self.table.setHorizontalHeaderLabels([f"{col}\n{comment_map.get(col.upper(), '')}\n{CUSTOM_MAP.get(col.upper(), '')}" for col in columns])
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeToContents)
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.setRowCount(0)  # 清空行准备填充数据

    def safe_str(self, val):

        if val is None:
            return ""

        if isinstance(val, bytes):
            return val.decode("utf-8", errors="ignore")

        return str(val)

    def append_row(self, row):
        current_rows = self.table.rowCount()
        self.table.setRowCount(current_rows + 1)
        for col_idx, val in enumerate(row):
            # value = "" if val is None else str(val)
            value = self.safe_str(val)
            self.table.setItem(current_rows, col_idx, QTableWidgetItem(value))

    def query_finished(self):
        self.show_status(False)
        QMessageBox.information(self, "提示", "数据加载完成")

    def stop_query(self):
        if self.query_thread and self.query_thread.isRunning():
            self.query_thread.stop()
            self.query_thread.wait()
            self.show_status(False)
            QMessageBox.information(self, "提示", "已停止SQL执行")

    def load_page(self, append):
        try:
            sql = f"""
            SELECT * FROM(
                SELECT t.*,ROWNUM rn
                FROM(
                {self.current_sql}
                ) t
                WHERE ROWNUM<={self.offset+PAGE_SIZE}
            )
            WHERE rn>{self.offset}
            """
            cursor = self.conn.cursor()
            self.current_cursor = cursor
            cursor.execute(sql)
            rows = cursor.fetchmany(PAGE_SIZE)
            if not rows:
                QMessageBox.information(self, "提示", "没有更多数据")
                self.offset -= PAGE_SIZE
                return
            columns = [col[0] for col in cursor.description]
            df = pd.DataFrame(rows, columns=columns)
            self.show_table(df, append)
        except Exception as e:
        # 安全转换异常信息
            try:
                msg = str(e)
            except:
                # 如果 str(e) 出错，就用 repr
                msg = repr(e)

    def show_table(self, df, append):
        columns = list(df.columns)
        if not append:
            self.table.clear()
            table = self.detect_table()
            comment_map = self.get_table_comments(table)
            self.table.setColumnCount(len(columns))
            for i, col in enumerate(columns):
                comment = comment_map.get(col.upper(), "")
                custom = CUSTOM_MAP.get(col.upper(), "")
                header = f"{col}\n{comment}\n{custom}"
                item = QTableWidgetItem(header)
                item.setTextAlignment(Qt.AlignCenter)
                self.table.setHorizontalHeaderItem(i, item)
            self.table.horizontalHeader().setDefaultAlignment(Qt.AlignCenter)
            self.table.horizontalHeader().setMinimumHeight(70)
            header = self.table.horizontalHeader()
            header.setSectionResizeMode(QHeaderView.ResizeToContents)
            header.setStretchLastSection(True)
            start_row = 0
        else:
            start_row = self.table.rowCount()

        self.table.setRowCount(start_row + len(df))
        for i in range(len(df)):
            for j in range(len(columns)):
                # value = "" if pd.isna(df.iat[i, j]) else str(df.iat[i, j]
                val = df.iat[i, j]

                if isinstance(val, bytes):
                    val = val.decode("utf-8", errors="ignore")

                value = "" if pd.isna(val) else str(val)

                self.table.setItem(start_row + i, j, QTableWidgetItem(value))
        self.table.resizeColumnsToContents()

    def detect_table(self):
        sql = self.current_sql.lower()
        if " from " not in sql:
            return None
        try:
            table = sql.split(" from ")[1].split()[0]
            table = table.replace("\n", "")
            return table.upper()
        except:
            return None

    def get_table_comments(self, table):
        if table in self.comment_cache:
            return self.comment_cache[table]
        cursor = self.conn.cursor()
        sql = f"""
        SELECT column_name, comments
        FROM all_col_comments
        WHERE table_name = '{table}'
        """
        cursor.execute(sql)
        rows = cursor.fetchall()
        comment_map = {}
        for col, com in rows:
            if col:
                comment_map[col.upper()] = com if com else ""
        self.comment_cache[table] = comment_map
        return comment_map

    def show_desc(self):
        try:
            table = self.detect_table()
            if not table:
                QMessageBox.information(self, "提示", "无法识别表名")
                return
            sql = f"""
            SELECT
                c.column_name,
                c.comments,
                t.data_type,
                t.data_length,
                t.nullable
            FROM all_tab_columns t
            LEFT JOIN all_col_comments c
            ON t.table_name=c.table_name
            AND t.column_name=c.column_name
            WHERE t.table_name='{table}'
            ORDER BY t.column_id
            """
            cursor = self.conn.cursor()
            cursor.execute(sql)
            rows = cursor.fetchall()
            columns = [col[0] for col in cursor.description]
            self.desc_table.clear()
            self.desc_table.setRowCount(len(rows))
            self.desc_table.setColumnCount(len(columns))
            self.desc_table.setHorizontalHeaderLabels(columns)
            for i, row in enumerate(rows):
                for j, val in enumerate(row):
                    self.desc_table.setItem(i, j, QTableWidgetItem(str(val)))
        except Exception as e:
        # 安全转换异常信息
            try:
                msg = str(e)
            except:
                # 如果 str(e) 出错，就用 repr
                msg = repr(e)

    def export_excel(self):
        file, _ = QFileDialog.getSaveFileName(self, "导出Excel", "", "Excel Files (*.xlsx)")
        if not file:
            return

        try:
            rows = self.table.rowCount()
            cols = self.table.columnCount()

            data = [
                [
                    self.table.item(r, c).text() if self.table.item(r, c) else ""
                    for c in range(cols)
                ]
                for r in range(rows)
            ]

            headers = [
                self.table.horizontalHeaderItem(c).text()
                for c in range(cols)
            ]

            df = pd.DataFrame(data, columns=headers)
            df.to_excel(file, index=False)

            QMessageBox.information(self, "提示", "导出成功")

        except Exception as e:
            self.show_error(str(e))

    def export_all_excel(self):
        file, _ = QFileDialog.getSaveFileName(self, "导出Excel", "", "Excel Files (*.xlsx)")
        if not file:
            return

        try:
            self.show_status(True)  # 👈 开始转圈

            sql = self.get_sql_to_execute()
            if not sql:
                return

            cursor = self.conn.cursor()
            cursor.execute(sql)

            columns = [col[0] for col in cursor.description]

            from openpyxl import Workbook

            max_rows = 1048576
            base, ext = os.path.splitext(file)

            file_index = 1
            row_count = 0

            wb = Workbook(write_only=True)
            ws = wb.create_sheet()

            ws.append(columns)

            while True:
                rows = cursor.fetchmany(5000)

                if not rows:
                    break

                for row in rows:
                    clean_row = []
                    for val in row:
                        if isinstance(val, bytes):
                            val = val.decode("utf-8", errors="ignore")
                        clean_row.append(val)

                    ws.append(clean_row)
                    row_count += 1

                    # 👉 关键：让UI刷新（不然看不到转圈）
                    if row_count % 1000 == 0:
                        QApplication.processEvents()

                    if row_count >= max_rows:
                        export_file = f"{base}_{file_index}{ext}"
                        wb.save(export_file)

                        file_index += 1
                        row_count = 0

                        wb = Workbook(write_only=True)
                        ws = wb.create_sheet()
                        ws.append(columns)

            if row_count > 0:
                export_file = f"{base}_{file_index}{ext}"
                wb.save(export_file)

            QMessageBox.information(self, "提示", f"导出完成，共 {file_index} 个文件")

        except Exception as e:
            try:
                msg = str(e)
            except:
                msg = repr(e)

            if isinstance(msg, bytes):
                msg = msg.decode("utf-8", errors="ignore")

            self.show_error(msg)

        finally:
            self.show_status(False)  # 👈 停止转圈

    # ================= 状态栏 =================
    def show_status(self, running):
        self.status_progress.setVisible(running)
        QApplication.processEvents()
    #
    # def show_error(self, msg):
    #     QMessageBox.critical(self, "错误", msg)

    def show_error(self, msg):
        if isinstance(msg, bytes):
            msg = msg.decode("utf-8", errors="ignore")
        dialog = QDialog(self)
        dialog.setWindowTitle("错误")
        dialog.resize(500, 300)

        layout = QVBoxLayout(dialog)

        # 可编辑文本框
        text_edit = QTextEdit(dialog)
        text_edit.setPlainText(msg)  # 显示错误信息
        text_edit.setReadOnly(False)  # 可以编辑
        layout.addWidget(text_edit)

        # 确认按钮
        ok_button = QPushButton("确定", dialog)
        ok_button.clicked.connect(dialog.accept)
        layout.addWidget(ok_button)

        dialog.setLayout(layout)
        dialog.exec()

    def insert_sql(self, sql):

        cursor = self.sql_edit.textCursor()
        cursor.insertText(sql)

    def insert_where(self, field):

        cursor = self.sql_edit.textCursor()
        cursor.insertText(f"{field} = ''")



if __name__ == "__main__":
    app = QApplication(sys.argv)
    window = HISSQLTool()
    window.show()
    sys.exit(app.exec())