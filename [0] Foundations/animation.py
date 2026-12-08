from canvas_window import CanvasWindow

def create_box(canvas, x, y):
    print('create_box')
    width = 10
    height = 10
    box_id = canvas.create_rectangle(
        x, y,
        x + width, y + height,
        fill='yellow')
    return box_id

def update(window, box_id):
    print('update')
    window.canvas.move(box_id, 0, 5)
    
    window.after(500, update, window, box_id)

def main():
    window = CanvasWindow()
    canvas = window.canvas
    
    box_id = create_box(canvas, 200, 20)
    
#     window.bind("<space>", my_func)
    
    update(window, box_id)
    
    window.mainloop()
    
main()