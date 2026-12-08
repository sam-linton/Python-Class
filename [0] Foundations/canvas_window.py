import ttkbootstrap as ttk

class CanvasWindow(ttk.Window):
    """This is designed to allow students to create a canvas hosted in a window with
    a single command:
    
    canvas = MyWindow().canvas
    """
    
    def __init__(self,
                 title = 'Canvas',
                 geometry = '1000x800',
                 bg = 'white'):
        super().__init__()
        self.title(title)
        self.geometry(geometry)
        self._canvas = ttk.Canvas()
        self._canvas.pack(expand = True, fill = 'both')
        self._canvas.configure(bg = bg)
        self._canvas.focus_set()
        self.update()
        
    @property
    def canvas(self):
        return self._canvas
    
    @property
    def width(self):
        return self.winfo_width()
    
    @property
    def height(self):
        return self.winfo_height()

