from PySide6 import QtWidgets
from PySide6.QtWidgets import QWidget, QVBoxLayout, QLineEdit, QPushButton, QLabel, QTableView, QMenu
from PySide6.QtCore import QTimer, Qt, QAbstractTableModel, Signal
from PySide6.QtGui import QFont

from field_map import CUSTOM_MAP
from table_map import TABLE_MAP


class DataDictModel(QAbstractTableModel):

    def __init__(self, data=None):
        super().__init__()

        self.headers = [
            "表名",
            "表名映射",
            "字段名",
            "注释",
            "字段映射",

            "类型"
        ]

        self.all_data = data or []
        self.display_data = self.all_data.copy()

    def rowCount(self, parent=None):
        return len(self.display_data)

    def columnCount(self, parent=None):
        return len(self.headers)

    def data(self, index, role=Qt.DisplayRole):

        if role == Qt.DisplayRole:
            return self.display_data[index.row()][index.column()]

        return None

    def headerData(self, section, orientation, role=Qt.DisplayRole):

        if role == Qt.DisplayRole and orientation == Qt.Horizontal:
            return self.headers[section]

        return None

    def set_data(self, data):

        self.beginResetModel()

        self.all_data = data
        self.display_data = data.copy()

        self.endResetModel()

    def filter(self, text):

        text = text.lower().strip()

        self.beginResetModel()

        if not text:
            self.display_data = self.all_data.copy()
            self.endResetModel()
            return

        result = []

        for row in self.all_data:

            table_name = str(row[0] or "").lower()
            table_map = str(row[1] or "").lower()
            column_name = str(row[2] or "").lower()
            field_map = str(row[3] or "").lower()
            comment = str(row[4] or "").lower()

            score = None

            if text == table_name:
                score = 0
            elif table_name.startswith(text):
                score = 1
            elif column_name.startswith(text):
                score = 2
            elif text in table_name:
                score = 3
            elif text in column_name:
                score = 4
            elif text in table_map:
                score = 5
            elif text in field_map:
                score = 6
            elif text in comment:
                score = 7

            if score is not None:
                result.append((score, row))

        result.sort(key=lambda x: x[0])

        self.display_data = [r[1] for r in result]

        self.endResetModel()


class DataDictWidget(QWidget):

    insert_sql = Signal(str)
    insert_where = Signal(str)

    def __init__(self, parent=None):

        super().__init__(parent)

        self.conn = None
        self.data_dict_cache = []

        self.load_text_timer = None
        self.dot_count = 0

        self.init_ui()

    def init_ui(self):

        layout = QVBoxLayout()

        self.dict_search_edit = QLineEdit()
        self.dict_search_edit.setPlaceholderText(
            "搜索 表名 / 表映射 / 字段 / 字段映射 / 注释"
        )

        # 实时搜索
        # self.dict_search_edit.textChanged.connect(self.model_filter)

        # 按回车搜索
        self.dict_search_edit.returnPressed.connect(self.on_search_enter)

        layout.addWidget(self.dict_search_edit)

        self.load_btn = QPushButton("加载数据字典")
        self.load_btn.clicked.connect(self.load_data_dict)

        layout.addWidget(self.load_btn)

        self.dict_table = QTableView()

        self.dict_table.setContextMenuPolicy(Qt.CustomContextMenu)
        self.dict_table.customContextMenuRequested.connect(self.show_menu)

        self.dict_table.doubleClicked.connect(self.handle_click)

        self.model = DataDictModel([])
        self.dict_table.setModel(self.model)

        self.dict_table.horizontalHeader().setStretchLastSection(True)
        self.dict_table.horizontalHeader().setDefaultSectionSize(120)



        layout.addWidget(self.dict_table)

        self.loading_label = QLabel("")
        self.loading_label.setAlignment(Qt.AlignRight | Qt.AlignBottom)

        font = QFont("Arial", 16, QFont.Bold)
        self.loading_label.setFont(font)
        self.loading_label.setStyleSheet("color: magenta;")

        layout.addWidget(self.loading_label)

        self.setLayout(layout)

        self.setMinimumWidth(650)

    def on_search_enter(self):

        text = self.dict_search_edit.text()

        self.model.filter(text)

    def set_conn(self, conn):
        self.conn = conn

    def model_filter(self, text):
        self.model.filter(text)

    # ---------------- 加载数据字典 ----------------

    def load_data_dict(self):

        if not self.conn:
            print("数据库未连接")
            return

        self.dot_count = 0

        self.loading_label.setText("正在加载数据字典")

        if not self.load_text_timer:
            self.load_text_timer = QTimer(self)
            self.load_text_timer.timeout.connect(self._animate_loading_text)

        self.load_text_timer.start(500)

        QTimer.singleShot(100, self._load_data_dict_real)

    def _animate_loading_text(self):

        self.dot_count = (self.dot_count + 1) % 4
        dots = "." * self.dot_count

        self.loading_label.setText(f"正在加载数据字典{dots}")

    def handle_click(self, index):

        row = index.row()
        col = index.column()

        table_name = self.model.display_data[row][0]
        column_name = self.model.display_data[row][2]

        if col == 0:
            sql = f"select * from {table_name};\n"
            self.insert_sql.emit(sql)

        elif col == 2:
            sql = f"select {column_name} from {table_name};\n"
            self.insert_sql.emit(sql)

    def show_menu(self, pos):

        index = self.dict_table.indexAt(pos)

        if not index.isValid():
            return

        row = index.row()

        column_name = self.model.display_data[row][2]

        menu = QMenu(self)

        where_action = menu.addAction("生成 WHERE 条件")

        action = menu.exec(self.dict_table.viewport().mapToGlobal(pos))

        if action == where_action:
            self.insert_where.emit(column_name)

    def _load_data_dict_real(self):

        try:

            cursor = self.conn.cursor()

            sql = """
            SELECT 
                t.table_name,
                t.column_name,
                c.comments,
                t.data_type
            FROM all_tab_columns t
            LEFT JOIN all_col_comments c
            ON t.table_name = c.table_name 
            AND t.column_name = c.column_name
            WHERE t.owner = :owner
            """

            cursor.execute(sql, owner='IIH')

            self.data_dict_cache = []

            while True:

                batch = cursor.fetchmany(500)

                if not batch:
                    break

                for row in batch:

                    table_name = row[0] or ""
                    column_name = row[1] or ""
                    comment = row[2] or ""
                    data_type = row[3] or ""

                    table_map = TABLE_MAP.get(table_name.upper(), "")
                    field_map = CUSTOM_MAP.get(column_name.upper(), "")

                    self.data_dict_cache.append([
                        table_name,
                        table_map,
                        column_name,
                        comment,
                        field_map,

                        data_type
                    ])

            self.model.set_data(self.data_dict_cache)

        except Exception as e:

            print("加载失败:", e)

        finally:

            if self.load_text_timer:
                self.load_text_timer.stop()

            self.loading_label.setText("")