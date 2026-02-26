import gi
gi.require_version('Gst', '1.0')
from gi.repository import Gst, GLib
import os
import argparse
import multiprocessing
import numpy as np
import setproctitle
import cv2
import time
import hailo
import logging
import mysql.connector
import threading
import requests
from datetime import datetime
from enum import IntEnum
import supervision as sv
from hailo_rpi_common import (
    get_default_parser,
    QUEUE,
    get_caps_from_pad,
    get_numpy_from_buffer,
    GStreamerApp,
    app_callback_class,
)

DB_CONFIG = {
    "host": "localhost",   # use this instead of localhost
    "user": "root",
    "password": "aum123",
    "database": "apc_db",
    #"port": 3306
}

# User-defined class to be used in the callback function
class user_app_callback_class(app_callback_class):
    def __init__(self):
        super().__init__()
        self.new_variable = 42  # New variable example
    
    def new_function(self):  # New function example
        return "The meaning of life is: "
        
class Direction(IntEnum):
    TOP_TO_BOTTOM = 1
    BOTTOM_TO_TOP = 2

class Area(IntEnum):
    TOP = 0
    MIDDLE = 1
    BOTTOM = 2

class Event(IntEnum):
    NONE = 0
    IN = 1
    OUT = 2
    VANISHED = 3

class Config:
    def __init__(self):
        # Initialize your default configuration here
        self.loglevel = logging.INFO
        self.indirection = Direction.BOTTOM_TO_TOP
        self.confidence = 50        #percent
        self.notinframecount = 100
        self.frame_resize_width = 240
        self.frame_resize_height = 680
        self.cross_over_line = 50 #percent
        self.cross_over_gap = 20   #percent
    

    def to_dict(self):
        # Return a dictionary containing all attributes and their values
        return {attr: getattr(self, attr) for attr in dir(self) if not callable(getattr(self, attr)) and not attr.startswith("__")}
        

class Counts:
    def __init__(self):
        self.totalin = 0
        self.totalout = 0
        self.onboard = 0
        self.oncam = 0

    def to_dict(self):
        # Return a dictionary containing all attributes and their values
        return {attr: getattr(self, attr) for attr in dir(self) if not callable(getattr(self, attr)) and not attr.startswith("__")}

class Object:
    def __init__(self, object_id):
        self.id = object_id
        self.leftcount = 0
        self.rightcount = 0
        self.totalcount = 0
        self.notinframecount = 0
        self.counted = False
        self.firstarea = None
        self.lastarea = None
        self.lasttimestamp = None

    def to_dict(self):
        # Return a dictionary containing all attributes and their values
        return {attr: getattr(self, attr) for attr in dir(self) if not callable(getattr(self, attr)) and not attr.startswith("__")}

class ObjectList:
    def __init__(self):
        self.objects = []

    def find_object_by_id(self, object_id):
        for obj in self.objects:
            if obj.id == object_id:
                return obj
        return None

    def remove_object_by_id(self, object_id):
        obj = self.find_object_by_id(object_id)
        if obj:
            self.objects.remove(obj)

def setup_logging(config):
    # Specify the subfolder name
    subfolder_name = "log"

    # Get the current script's directory
    current_directory = os.path.dirname(os.path.abspath(__file__))

    # Create the full path for the subfolder
    subfolder_path = os.path.join(current_directory, subfolder_name)

    # Check if the subfolder exists, and create it if not
    if not os.path.exists(subfolder_path):
        os.makedirs(subfolder_path)
        
    # Get the full path of the current script
    script_path = os.path.abspath(__file__)

    # Get the file name of the current script
    script_name = os.path.basename(script_path)

    log_file_path = script_path.replace(script_name, "") + "log/" + script_name.replace(".py", "") + ".log"

    logging.basicConfig(
        filename=log_file_path,
        filemode='a',
        format='%(asctime)s - %(levelname)s - %(message)s',
        level=config.loglevel
    )
    console_handler = logging.StreamHandler()
    console_handler.setLevel(config.loglevel)  # Adjust as needed
    console_formatter = logging.Formatter('%(levelname)s - %(message)s')
    console_handler.setFormatter(console_formatter)
    logging.getLogger().addHandler(console_handler)
        
# User-defined callback function
def app_callback(pad, info, user_data):
    buffer = info.get_buffer()
    if buffer is None:
        return Gst.PadProbeReturn.OK

    roi = hailo.get_roi_from_buffer(buffer)
    hailo_detections = roi.get_objects_typed(hailo.HAILO_DETECTION)
    person_detections = [detection for detection in hailo_detections if detection.get_label() == "person"]
    n = len(person_detections)
    format, w, h = get_caps_from_pad(pad)
    
    boxes = np.zeros((n, 4))
    confidence = np.zeros(n)
    class_id = np.zeros(n)
    tracker_id = np.empty(n)
    system_timestamp = time.time()

    for i, detection in enumerate(person_detections):
        class_id[i] = detection.get_class_id()
        confidence[i] = detection.get_confidence()
        tracker_id[i] = detection.get_objects_typed(hailo.HAILO_UNIQUE_ID)[0].get_id()
        bbox = detection.get_bbox()
        boxes[i] = [bbox.xmin() * w, bbox.ymin() * h, bbox.xmax() * w, bbox.ymax() * h]
        print("Tracker ID:", int(tracker_id[i]))
        if confidence[i] * 100 >= config.confidence:
                    object_ref = object_list.find_object_by_id(tracker_id[i])
                    if not object_ref:
                        object_list.objects.append(Object(tracker_id[i]))
                        object_ref = object_list.objects[-1]
                    update_object_counts(boxes[i], object_ref, config, system_timestamp)
    counts.oncam = n
    remove_old_objects(object_list, system_timestamp, counts, config)
    counts.onboard = max(0,counts.totalin - counts.totalout)
    #counts.onboard = (counts.totalin - counts.totalout)
    #counts.onboard = 11
    logging.info(counts.to_dict())
    textoverlay = app.pipeline.get_by_name("hailo_text")
    textoverlay.set_property('text', f'OUT: {counts.totalout}   |   In: {counts.totalin}\n Total:{counts.onboard}')
    textoverlay.set_property('font-desc', 'Sans 36')
    return Gst.PadProbeReturn.OK
 
def update_object_counts(bbox, object_ref, config, system_timestamp):
    centroid = int((bbox[1] + bbox[3]) / 2)
    #centroid = int(bbox[3]) 
    print("Centroid:",centroid)
    print("Top:",config.top)
    print("Bottom:",config.bottom)
    if centroid < config.top:
        if object_ref.totalcount == 0:
            object_ref.firstarea = Area.TOP
        object_ref.lastarea = Area.TOP

    elif centroid >= config.bottom:
        if object_ref.totalcount == 0:
            object_ref.firstarea = Area.BOTTOM
        object_ref.lastarea = Area.BOTTOM
        
    else:
        if object_ref.totalcount == 0:
            object_ref.firstarea = Area.MIDDLE
        object_ref.lastarea = Area.MIDDLE

    object_ref.notinframecount = 0
    object_ref.totalcount += 1
    object_ref.lasttimestamp = system_timestamp
    print(f"ID:{object_ref.id} First:{object_ref.firstarea} Last:{object_ref.lastarea}")

    if (not object_ref.counted and object_ref.firstarea != object_ref.lastarea and object_ref.lastarea != Area.MIDDLE):
        update_inout_counts(object_ref, object_list, counts, config, system_timestamp)
#        object_ref.counted = True
        object_ref.firstarea = object_ref.lastarea
        logging.info(f"Counted id:{object_ref.id}")
    '''detections = sv.Detections(
            xyxy=boxes, 
            confidence=confidence, 
            class_id=class_id,
            tracker_id=tracker_id)

    line_zone.trigger(detections)
    total = line_zone.out_count - line_zone.in_count
    if total < 0:
        total = 0
    # Convert the buffer to a numpy array to manipulate it with OpenCV
    frame = get_numpy_from_buffer(buffer, format, w, h)
    cv2.line(frame, (280,390), (400,390), (0,0,0), 2)
    frame = cv2.cvtColor(frame, cv2.COLOR_RGB2BGR)
    user_data.set_frame(frame)
        
    textoverlay = app.pipeline.get_by_name("hailo_text")
    #textoverlay.set_property('text', f'_________________________________________________________________________________')
    textoverlay.set_property('text', f'OUT: {line_zone.in_count}   |   In: {line_zone.out_count}\n Total:{total}')
    textoverlay.set_property('font-desc', 'Sans 36')'''


def remove_old_objects(object_list, system_timestamp, counts, config):
    for obj in object_list.objects:
        if config.loglevel == logging.DEBUG:
            logging.debug(obj.to_dict())
        if obj.lasttimestamp != system_timestamp:
            if obj.notinframecount + 1 > config.notinframecount:
                object_list.remove_object_by_id(obj.id)
                logging.info(f"Removed id:{obj.id}")
            else:
                obj.notinframecount += 1
                
                
def insertToDB(object_id, event_type):
    conn = None
    cursor = None
    try:
        conn = mysql.connector.connect(**DB_CONFIG)
        cursor = conn.cursor()

        query = """
        INSERT INTO events (timestamp, object_id, event_type, sent_to_server)
        VALUES (NOW(), %s, %s, FALSE)
        """

        cursor.execute(query, (int(object_id), event_type))
        conn.commit()

    except Exception as e:
        logging.error(f"DB Insert Error: {e}")

    finally:
        if cursor:
            cursor.close()
        if conn:
            conn.close()
                
def update_inout_counts(obj, object_list, counts, config, system_timestamp):

    event_type = None

    # Moving UP (Bottom ? Top)
    if obj.firstarea == Area.BOTTOM and obj.lastarea == Area.TOP:
        if config.indirection == Direction.BOTTOM_TO_TOP:
            counts.totalin += 1
            event_type = "entry"
        else:
            counts.totalout += 1
            event_type = "exit"

    # Moving DOWN (Top ? Bottom)
    elif obj.firstarea == Area.TOP and obj.lastarea == Area.BOTTOM:
        if config.indirection == Direction.TOP_TO_BOTTOM:
            counts.totalin += 1
            event_type = "entry"
        else:
            counts.totalout += 1
            event_type = "exit"

    if event_type:
        print("CROSS DETECTED:", obj.id, obj.firstarea, obj.lastarea)
        print("EVENT TYPE:", event_type)
        insertToDB(obj.id, event_type)
        logging.info(f"Inserted {event_type} for ID {obj.id}")
        

# User GStreamer Application
class GStreamerDetectionApp(GStreamerApp):
    def __init__(self, args, user_data):
        super().__init__(args, user_data)
        self.rtsp_url = "rtsp://admin3:Auminfotech7893@192.168.100.117:554/cam/realmonitor?channel=1&subtype=1&unicast=true&proto=Onvif"
        self.batch_size = 1
        self.network_width = 640
        self.network_height = 640
        self.network_format = "RGB"
        nms_score_threshold = 0.3 
        nms_iou_threshold = 0.45
        self.saving = args.save

        new_postprocess_path = os.path.join(self.current_path, '../resources/libyolo_hailortpp_post.so')
        if os.path.exists(new_postprocess_path):
            self.default_postprocess_so = new_postprocess_path
        else:
            self.default_postprocess_so = os.path.join(self.postprocess_dir, 'libyolo_hailortpp_post.so')

        if args.hef_path is not None:
            self.hef_path = args.hef_path
        elif args.network == "yolov6n":
            self.hef_path = os.path.join(self.current_path, '../resources/yolov6n.hef')
        elif args.network == "yolov8s":
            self.hef_path = os.path.join(self.current_path, '../resources/yolov8s_h8l.hef')
        elif args.network == "yolox_s_leaky":
            self.hef_path = os.path.join(self.current_path, '../resources/yolox_s_leaky_h8l_mz.hef')
        else:
            assert False, "Invalid network type"

        # User-defined label JSON file
        if args.labels_json is not None:
            self.labels_config = f' config-path={args.labels_json} '
            # Temporary code
            if not os.path.exists(new_postprocess_path):
                print("New postprocess so file is missing. It is required to support custom labels. Check documentation for more information.")
                exit(1)
        else:
            self.labels_config = ''

        self.app_callback = app_callback
    
        self.thresholds_str = (
            f"nms-score-threshold={nms_score_threshold} "
            f"nms-iou-threshold={nms_iou_threshold} "
            f"output-format-type=HAILO_FORMAT_TYPE_FLOAT32"
        )

        setproctitle.setproctitle("Hailo Detection App")

        self.create_pipeline()

    def get_pipeline_string(self):
        if self.source_type == "rpi":
            source_element = (
                "libcamerasrc name=src_0 ! "
#                "libcamerasrc auto-focus-mode=AfModeManual ! "
                f"video/x-raw, format={self.network_format}, wwidth=1536, height=864  ! "
                + QUEUE("queue_src_scale")
                + "videoscale ! "
                f"video/x-raw, format={self.network_format}, width={self.network_width}, height={self.network_height}, framerate=30/1 ! "
            )
        elif self.source_type == "usb":
            source_element = (
                f"v4l2src device={self.video_source} name=src_0 ! "
                "video/x-raw, width=640, height=480, framerate=30/1 ! "
            )
            '''source_element = (
            f"rtspsrc location={self.rtsp_url} name=src_0 ! "
            "rtph264depay ! h264parse ! "
            "decodebin ! "
            "videoscale ! videoconvert ! "
            )#workaround for rtsp'''

        else:
            source_element = (
                f"filesrc location={self.video_source} name=src_0 ! "
                + QUEUE("queue_dec264")
                + " qtdemux ! h264parse ! avdec_h264 max-threads=2 ! "
                " video/x-raw, format=I420 ! "
            )
        source_element += QUEUE("queue_scale")
        source_element += "videoscale n-threads=2 ! "
        source_element += QUEUE("queue_src_convert")
        source_element += "videoconvert n-threads=3 name=src_convert qos=false ! "
        source_element += f"video/x-raw, format={self.network_format}, width={self.network_width}, height={self.network_height}, pixel-aspect-ratio=1/1 ! "

        pipeline_string = (
            "hailomuxer name=hmux "
            + source_element
            + "tee name=t ! "
            + QUEUE("bypass_queue", max_size_buffers=20)
            + "hmux.sink_0 "
            + "t. ! "
            + QUEUE("queue_hailonet")
            + "videoconvert n-threads=3 ! "
            f"hailonet hef-path={self.hef_path} batch-size={self.batch_size} {self.thresholds_str} force-writable=true ! "
            + QUEUE("queue_hailofilter")
            + f"hailofilter so-path={self.default_postprocess_so} {self.labels_config} qos=false ! "
            + QUEUE("queue_hailotracker")
            + "hailotracker keep-tracked-frames=100 keep-new-frames=100 keep-lost-frames=100 ! "
            + QUEUE("queue_hmuc")
            + "hmux.sink_1 "
            + "hmux. ! "
            + QUEUE("queue_hailo_python")
            + QUEUE("queue_user_callback")
            + "identity name=identity_callback ! "
            + QUEUE("queue_hailooverlay")
            + "hailooverlay ! "
            + QUEUE("queue_videoconvert")
            + "videoconvert n-threads=3 qos=false ! "
            + QUEUE("queue_textoverlay")
            + "textoverlay name=hailo_text text='' valignment=top halignment=center ! "
            )
        if self.saving is None:
            pipeline_string += QUEUE("queue_hailo_display")
            pipeline_string += f"fpsdisplaysink video-sink={self.video_sink} name=hailo_display sync={self.sync} text-overlay={self.options_menu.show_fps} signal-fps-measurements=true "
        else:
            pipeline_string += (
            f"{QUEUE('queue_save')} "
            "videoconvert ! "
            "x264enc bitrate=6000 speed-preset=ultrafast tune=zerolatency ! "
            "matroskamux ! "
            f"filesink location={self.saving} "
            )

        
        '''pipeline_string = (
            f"rtspsrc location={self.rtsp_url} name=src_0 ! "
            "rtph264depay ! h264parse ! "
            "decodebin ! "
            "videoscale ! videoconvert ! "
            f"video/x-raw, format={self.network_format}, width={self.network_width}, height={self.network_height} ! "
            f"hailonet hef-path={self.hef_path} batch-size={self.batch_size} {self.thresholds_str} ! "
            f"hailofilter so-path={self.default_postprocess_so} qos=false ! "
            "queue ! hailooverlay ! "
            "videoconvert ! fpsdisplaysink video-sink=xvimagesink sync=false name=sink"
        )'''
        print(pipeline_string)
        return pipeline_string
        
def push_data_to_server():
    try:
        conn = mysql.connector.connect(**DB_CONFIG)

        # --- STEP 1: READ UNSENT EVENTS ---
        read_cursor = conn.cursor(dictionary=True)

        read_cursor.execute("""
            SELECT id, timestamp, event_type
            FROM events
            WHERE sent_to_server = FALSE
            ORDER BY timestamp ASC
        """)
        rows = read_cursor.fetchall()

        if not rows:
            print("No new events to send.")
            read_cursor.close()
            conn.close()
            return

        first_timestamp = rows[0]["timestamp"]
        entered = sum(1 for r in rows if r["event_type"] == "entry")
        exited = sum(1 for r in rows if r["event_type"] == "exit")

        payload = {
            "timestamp": str(first_timestamp),
            "entered": entered,
            "exited": exited
        }

        print("Sending:", payload)

        response = requests.post(
            "http://192.168.10.127:5000/apc",
            json=payload,
            timeout=5
        )

        print("Server response:", response.status_code)

        if response.status_code == 200:

            ids = [r["id"] for r in rows]
            print("IDs to update:", ids)

            # --- STEP 2: USE NEW CURSOR FOR UPDATE ---
            update_cursor = conn.cursor()

            format_strings = ','.join(['%s'] * len(ids))
            update_query = f"""
                UPDATE events
                SET sent_to_server = TRUE
                WHERE id IN ({format_strings})
            """

            update_cursor.execute(update_query, tuple(ids))
            conn.commit()

            print("Rows marked as sent.")

            update_cursor.close()

        read_cursor.close()
        conn.close()

    except Exception as e:
        print("Push error:", e)

def background_sync_thread():
    while True:
        print("Sync thread running...")
        try:
            push_data_to_server()
            time.sleep(30)
        except Exception as e:
            logging.error(f"Thread crash prevented: {e}")
            time.sleep(5)


if __name__ == "__main__":
    user_data = user_app_callback_class()

    START = sv.Point(320,0)
    END = sv.Point(320,480)
    config = Config()
    setup_logging(config)
    counts = Counts()
    object_list = ObjectList()
    w = config.frame_resize_width
    h = config.frame_resize_height
    config.top = int(h * ((config.cross_over_line - (config.cross_over_gap / 2)) / 100))
    config.bottom = int(h * ((config.cross_over_line + (config.cross_over_gap / 2)) / 100))
    logging.info(config.to_dict())
    #start = Point(0, 0)  # Replace x1, y1 with actual coordinates
    #end = Point(640, 640)    # Replace x2, y2 with actual coordinates
    #center_x = (start.x + end.x) / 2
    #center_y = (start.y + end.y) / 2
    #center = sv.Point(center_x, center_y)
    #center = sv.Point(center_x, center_y)
    #trigger = [center]

    line_zone = sv.LineZone(start=START, end=END, triggering_anchors=(sv.Position.BOTTOM_LEFT, sv.Position.BOTTOM_RIGHT))
    #line_zone = sv.LineZone(start=START, end=END, triggering_anchors=trigger)
#    line_zone = sv.LineZone(start=START, end=END)
    parser = get_default_parser()
    parser.add_argument("--save", type=str, default=None, help="Directory to save video to file (default: not saving)")
    parser.add_argument(
        "--network",
        default="yolov6n",
        choices=['yolov6n', 'yolov8s', 'yolox_s_leaky'],
        help="Which Network to use, default is yolov6n",
    )
    parser.add_argument(
        "--hef-path",
        default=None,
        help="Path to HEF file",
    )
    parser.add_argument(
        "--labels-json",
        default=None,
        help="Path to custom labels JSON file",
    )
    parser.add_argument("--initial-totalin", type=int, default=0)
    parser.add_argument("--initial-totalout", type=int, default=0)
    parser.add_argument("--initial-onboard", type=int, default=0)

    args = parser.parse_args()
    
    counts.totalin = args.initial_totalin
    counts.totalout = args.initial_totalout
    counts.onboard = args.initial_onboard
    
    threading.Thread(target=background_sync_thread, daemon=True).start()
    
    
    app = GStreamerDetectionApp(args, user_data)
    app.run()
